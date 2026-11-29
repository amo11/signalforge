"""Unity Catalog metric views as code (pure Python; Spark only in the setup job).

Each `metric_views/<name>.yml` holds a native metric view definition (`definition:`, applied
as-is with `CREATE OR REPLACE VIEW ... WITH METRICS LANGUAGE YAML`) plus what the repo needs
around it: tags and example questions. `${catalog}` in the definition is replaced per target.

`problems()` checks a definition against the table contracts without Spark: sources exist,
every dimension and measure is documented, column references are real columns, and
MEASURE() only refers to measures defined before it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from signalforge.metadata.contracts import MAX_TABLE_COMMENT, REQUIRED_TAGS, Contract, sql_str

SCHEMA = "metrics"
VERSION = "1.1"
MIN_EXAMPLES = 6
CATALOG_TOKEN = "${catalog}"
_NAME = re.compile(r"[a-z][a-z0-9_]*")
_TABLE_REF = re.compile(r"\$\{catalog\}\.([a-z_]+\.[a-z0-9_]+)")
_STRING = re.compile(r"'(?:[^'\\]|\\.)*'")
_TOKEN = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\b(\s*\()?")
_QUALIFIED = re.compile(r"\b([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)\b")
_MEASURE_REF = re.compile(r"\bMEASURE\s*\(\s*`?([a-z][a-z0-9_]*)`?\s*\)", re.I)
# Bare words in an expression that are SQL, not column names.
_SQL_WORDS = {
    "and", "or", "not", "is", "null", "true", "false", "case", "when", "then", "else", "end",
    "filter", "where", "as", "distinct", "in", "between", "like", "interval",
    "date", "timestamp", "int", "bigint", "double", "string", "boolean", "decimal",
    "day", "week", "month", "quarter", "year",
}


@dataclass
class MetricView:
    view: str                         # "metrics.<name>"
    tags: dict[str, str]
    definition: dict                  # native metric view YAML (version, comment, source, joins, dimensions, measures)
    example_questions: list[dict] = field(default_factory=list)   # {question, sql}
    caveats: list[str] = field(default_factory=list)
    cannot_answer: list[str] = field(default_factory=list)   # questions that look in scope but aren't
    path: Path | None = None

    @property
    def name(self) -> str:
        return self.view.split(".")[1]

    @property
    def comment(self) -> str:
        return " ".join(str(self.definition.get("comment", "")).split())

    @property
    def dimensions(self) -> list[dict]:
        return list(self.definition.get("dimensions") or [])

    @property
    def measures(self) -> list[dict]:
        return list(self.definition.get("measures") or [])

    @property
    def joins(self) -> list[dict]:
        return list(self.definition.get("joins") or [])

    def source_tables(self) -> list[str]:
        """'<schema>.<table>' of the main source and every join, in order."""
        out = _TABLE_REF.findall(str(self.definition.get("source", "")))
        for j in self.joins:
            out += _TABLE_REF.findall(str(j.get("source", "")))
        return list(dict.fromkeys(out))

    def uc_comment(self) -> str:
        """The view comment Unity Catalog (and Genie) sees: purpose, then every caveat, then what
        the view can't answer, so an agent declines instead of guessing."""
        parts = [self.comment]
        if self.caveats:
            parts.append("Caveats: " + " ".join(" ".join(c.split()) for c in self.caveats))
        if self.cannot_answer:
            parts.append("Cannot answer: " + " ".join(" ".join(c.split()) for c in self.cannot_answer))
        return " ".join(parts)

    def yaml_body(self, catalog: str) -> str:
        body = yaml.safe_dump({**self.definition, "comment": self.uc_comment()}, sort_keys=False, allow_unicode=True, width=10_000)
        return body.replace(CATALOG_TOKEN, catalog)

    def create_statement(self, catalog: str) -> str:
        return (f"CREATE OR REPLACE VIEW {catalog}.{self.view}\nWITH METRICS\nLANGUAGE YAML\n"
                f"AS $$\n{self.yaml_body(catalog)}$$")

    def tag_statement(self, catalog: str) -> str:
        pairs = ", ".join(f"{sql_str(k)} = {sql_str(v)}" for k, v in sorted(self.tags.items()))
        return f"ALTER VIEW {catalog}.{self.view} SET TAGS ({pairs})"

    def smoke_query(self, catalog: str) -> str:
        """One query that evaluates every measure, so a broken definition fails setup, not a user."""
        ms = ", ".join(f"MEASURE(`{m['name']}`) AS `{m['name']}`" for m in self.measures)
        return f"SELECT {ms} FROM {catalog}.{self.view}"


class _Yaml12Loader(yaml.SafeLoader):
    """SafeLoader with YAML 1.2 booleans: only true/false. PyYAML follows YAML 1.1, where a
    join's `on:` key would load as the boolean True and Databricks would reject the view."""


_Yaml12Loader.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:bool"]
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Yaml12Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))


def load(path: Path) -> MetricView:
    raw = yaml.load(path.read_text(encoding="utf-8"), Loader=_Yaml12Loader)  # noqa: S506 (safe loader subclass)
    return MetricView(
        view=raw["view"], tags={k: str(v) for k, v in (raw.get("tags") or {}).items()},
        definition=dict(raw["definition"]), example_questions=list(raw.get("example_questions") or []),
        caveats=list(raw.get("caveats") or []), cannot_answer=list(raw.get("cannot_answer") or []), path=path,
    )


def load_all(root: Path) -> list[MetricView]:
    return [load(p) for p in sorted(Path(root).glob("*.yml"))]


def column_refs(expr: str, aliases: set[str]) -> tuple[set[str], set[tuple[str, str]]]:
    """(bare column names, (join alias, column) pairs) referenced by a SQL expression."""
    text = _STRING.sub("''", expr)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    qualified = {(a, col) for a, col in _QUALIFIED.findall(text) if a in aliases}
    text = _QUALIFIED.sub(lambda m: " " if m.group(1) in aliases else m.group(0), text)
    text = _MEASURE_REF.sub(" ", text)
    bare = set()
    for word, call in _TOKEN.findall(text):
        if call or word.lower() in _SQL_WORDS or word.isupper():
            continue                  # function call, SQL keyword, or an upper-case literal like DATE
        bare.add(word)
    return bare, qualified


def problems(mv: MetricView, contracts: dict[str, Contract]) -> list[str]:
    """Everything wrong with a metric view (empty list = good)."""
    out = []
    d = mv.definition
    if not re.fullmatch(rf"{SCHEMA}\.[a-z][a-z0-9_]*", mv.view):
        out.append(f"bad view name {mv.view!r} (expected '{SCHEMA}.<name>')")
    if mv.path is not None and mv.path.stem != mv.view.split(".")[-1]:
        out.append(f"file {mv.path.name} should be named {mv.view.split('.')[-1]}.yml")
    if str(d.get("version")) != VERSION:
        out.append(f"definition.version must be {VERSION}")
    if not mv.comment:
        out.append("definition.comment is empty")
    for t in REQUIRED_TAGS:
        if not mv.tags.get(t):
            out.append(f"missing tag {t!r}")
    if mv.tags.get("layer") != SCHEMA:
        out.append(f"tag layer should be {SCHEMA!r}")

    main = _TABLE_REF.findall(str(d.get("source", "")))
    if len(main) != 1:
        out.append("source must name exactly one ${catalog}.<schema>.<table>")
    tables = mv.source_tables()
    for t in tables:
        if t not in contracts:
            out.append(f"source {t} has no contract")
    if out:
        return out

    aliases = {}
    for j in mv.joins:
        refs = sorted(set(_TABLE_REF.findall(str(j.get("source", "")))))
        if not j.get("name") or len(refs) != 1:
            out.append(f"join {j.get('name')!r} needs a name and exactly one ${{catalog}} table in its source")
            continue
        aliases[j["name"]] = contracts[refs[0]]
        if "source." not in str(j.get("on", "")):
            out.append(f"join {j['name']}: 'on' must relate source.<col> to {j['name']}.<col>")
    base = contracts[main[0]]

    def check_expr(kind: str, item: dict, known_measures: set[str]):
        bare, qualified = column_refs(str(item["expr"]), set(aliases) | {"source"})
        for col in sorted(bare):
            if col not in base.columns:
                out.append(f"{kind} {item['name']}: {col!r} is not a column of {base.table}")
        for a, col in sorted(qualified):
            cols = base.columns if a == "source" else aliases[a].columns
            if col not in cols:
                out.append(f"{kind} {item['name']}: {a}.{col} is not a column")
        for m in _MEASURE_REF.findall(str(item["expr"])):
            if kind == "dimension":
                out.append(f"dimension {item['name']}: dimensions can't use MEASURE()")
            elif m not in known_measures:
                out.append(f"measure {item['name']}: MEASURE({m}) must refer to a measure defined above it")

    seen: set[str] = set()
    measures: set[str] = set()
    for kind, items in (("dimension", mv.dimensions), ("measure", mv.measures)):
        if not items:
            out.append(f"no {kind}s")
        for item in items:
            name = item.get("name", "")
            if not _NAME.fullmatch(str(name)):
                out.append(f"{kind} name {name!r} must be snake_case")
                continue
            if name in seen:
                out.append(f"duplicate name {name!r}")
            seen.add(name)
            for key in ("expr", "comment", "display_name"):
                if not str(item.get(key, "")).strip():
                    out.append(f"{kind} {name}: missing {key}")
            if item.get("expr"):
                check_expr(kind, item, measures)
            if kind == "measure":
                measures.add(name)

    if not mv.cannot_answer:
        out.append("cannot_answer is empty: say what the view can't answer so agents decline instead of guessing")
    if len(mv.uc_comment()) > MAX_TABLE_COMMENT:
        out.append(f"comment + caveats + cannot_answer is {len(mv.uc_comment())} chars (max {MAX_TABLE_COMMENT})")
    if len(mv.example_questions) < MIN_EXAMPLES:
        out.append(f"needs at least {MIN_EXAMPLES} example questions (has {len(mv.example_questions)})")
    if len({q.get("question") for q in mv.example_questions}) != len(mv.example_questions):
        out.append("duplicate example question")
    for q in mv.example_questions:
        sql = str(q.get("sql", ""))
        if not str(q.get("question", "")).strip() or mv.view not in sql or "MEASURE(" not in sql:
            out.append(f"example {q.get('question')!r} must query {mv.view} with MEASURE()")
    return out
