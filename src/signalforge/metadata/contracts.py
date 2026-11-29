"""Load, validate and apply table contracts (pure Python; Spark only in the setup job)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

REQUIRED_TAGS = ("layer", "domain", "source", "refresh", "contains_pii")
LINEAGE_COLUMNS = {
    "_ingest_ts": {"description": "When this row was written (UTC). Carried-forward rows keep their original value.",
                   "unit": "timestamp UTC"},
    "_batch_id": {"description": "Id of the job run that wrote this row. Join to ops.ingest_log.batch_id."},
    "_source": {"description": "Source system that produced this row, e.g. yfinance."},
}
LINEAGE_SILVER_COLUMNS = {
    "_built_ts": {"description": "When the build task wrote this row (UTC).", "unit": "timestamp UTC"},
    "_batch_id": {"description": "Id of the build run that wrote this row. Join to ops.dq_results.batch_id."},
}
QUALITY_ACTIONS = ("quarantine", "warn", "fail")
MAX_TABLE_COMMENT = 1000
MAX_COLUMN_COMMENT = 255


@dataclass
class Contract:
    table: str                       # "<schema>.<table>"
    description: str
    grain: str
    ds: str
    refresh: str
    source: str
    primary_key: list[str]
    tags: dict[str, str]
    columns: dict[str, dict]         # name -> {description, unit?, example?, values?}
    caveats: list[str] = field(default_factory=list)
    joins: list[str] = field(default_factory=list)
    example_questions: list[dict] = field(default_factory=list)   # {question, sql}
    # Data quality rules: {name, check (SQL boolean, true = good), action, description}.
    # action=quarantine: checked on the SOURCE rows; failing rows go to quarantine.silver_rejects.
    # action=warn: checked on the OUTPUT rows; counted in ops.dq_results, rows are kept.
    # action=fail: checked on the OUTPUT rows; any failure stops the table from being written.
    quality: list[dict] = field(default_factory=list)

    @property
    def schema(self) -> str:
        return self.table.split(".")[0]

    @property
    def name(self) -> str:
        return self.table.split(".")[1]

    def table_comment(self) -> str:
        """What an agent sees first: purpose, grain, what ds means, the key caveat."""
        parts = [self.description.strip(), f"Grain: {self.grain}.", f"ds = {self.ds}.",
                 f"Refresh: {self.refresh}."]
        if self.caveats:
            parts.append("Caveat: " + self.caveats[0])
        return " ".join(" ".join(parts).split())

    def column_comment(self, col: str) -> str:
        c = self.columns[col]
        text = c["description"].strip()
        if c.get("unit"):
            text += f" Unit: {c['unit']}."
        if c.get("values"):
            text += f" Values: {c['values']}."
        if c.get("example") is not None:
            text += f" Example: {c['example']}."
        return " ".join(text.split())


def load(path: Path) -> Contract:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    cols = dict(raw.get("columns") or {})
    lineage = raw.get("lineage")
    if lineage:
        extra = LINEAGE_SILVER_COLUMNS if lineage == "silver" else LINEAGE_COLUMNS
        for k, v in extra.items():
            cols.setdefault(k, dict(v))
    return Contract(
        table=raw["table"], description=raw["description"], grain=raw["grain"], ds=raw["ds"],
        refresh=raw["refresh"], source=raw["source"], primary_key=list(raw["primary_key"]),
        tags={k: str(v) for k, v in (raw.get("tags") or {}).items()}, columns=cols,
        caveats=list(raw.get("caveats") or []), joins=list(raw.get("joins") or []),
        example_questions=list(raw.get("example_questions") or []),
        quality=list(raw.get("quality") or []),
    )


def load_all(root: Path) -> list[Contract]:
    return [load(p) for p in sorted(Path(root).glob("*/*.yml"))]


def problems(c: Contract, actual_columns: list[str] | None = None) -> list[str]:
    """Everything wrong with a contract (empty list = good). Optionally checks real columns."""
    out = []
    if not re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", c.table):
        out.append(f"bad table name {c.table!r} (expected '<schema>.<table>')")
    for t in REQUIRED_TAGS:
        if not c.tags.get(t):
            out.append(f"missing tag {t!r}")
    if c.tags.get("layer") and c.tags["layer"] != c.schema:
        out.append(f"tag layer={c.tags['layer']!r} but schema is {c.schema!r}")
    for col, meta in c.columns.items():
        if not (meta or {}).get("description", "").strip():
            out.append(f"column {col!r} has no description")
        elif len(c.column_comment(col)) > MAX_COLUMN_COMMENT:
            out.append(f"column {col!r} comment is over {MAX_COLUMN_COMMENT} chars")
    for k in c.primary_key:
        if k not in c.columns:
            out.append(f"primary key column {k!r} is not a column")
    if "ds" not in c.columns:
        out.append("no ds column (every table is partitioned by ds)")
    if len(c.table_comment()) > MAX_TABLE_COMMENT:
        out.append(f"table comment is over {MAX_TABLE_COMMENT} chars")
    if not c.example_questions:
        out.append("no example_questions")
    names = [q.get("name") for q in c.quality]
    if len(set(names)) != len(names):
        out.append("duplicate quality rule names")
    for q in c.quality:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", q.get("name") or ""):
            out.append(f"quality rule needs a snake_case name: {q!r}")
        if q.get("action") not in QUALITY_ACTIONS:
            out.append(f"quality rule {q.get('name')!r}: action must be one of {QUALITY_ACTIONS}")
        if not (q.get("check") or "").strip() or not (q.get("description") or "").strip():
            out.append(f"quality rule {q.get('name')!r} needs a check and a description")
        if ";" in (q.get("check") or ""):
            out.append(f"quality rule {q.get('name')!r}: check must be a single SQL expression")
    if actual_columns is not None:
        missing = [x for x in actual_columns if x not in c.columns]
        extra = [x for x in c.columns if x not in actual_columns]
        if missing:
            out.append(f"table columns not in contract: {missing}")
        if extra:
            out.append(f"contract columns not in table: {extra}")
    return out


def sql_str(s: str) -> str:
    """Single-quoted SQL string literal."""
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def pk_name(c: Contract) -> str:
    return f"pk_{c.schema}_{c.name}"


def comment_statements(c: Contract, fq: str, current_table: str | None,
                       current_cols: dict[str, str | None]) -> list[str]:
    """COMMENT statements, only where the comment differs (each one is a Delta commit)."""
    out = []
    if current_table != c.table_comment():
        out.append(f"COMMENT ON TABLE {fq} IS {sql_str(c.table_comment())}")
    for col in c.columns:
        if current_cols.get(col) != c.column_comment(col):
            out.append(f"ALTER TABLE {fq} ALTER COLUMN `{col}` COMMENT {sql_str(c.column_comment(col))}")
    return out


def tag_statements(c: Contract, fq: str) -> list[str]:
    """Table tags plus a `unit` tag on each column that has one (idempotent, UC-only)."""
    pairs = ", ".join(f"{sql_str(k)} = {sql_str(v)}" for k, v in sorted(c.tags.items()))
    out = [f"ALTER TABLE {fq} SET TAGS ({pairs})"]
    for col, meta in c.columns.items():
        if meta.get("unit"):
            out.append(f"ALTER TABLE {fq} ALTER COLUMN `{col}` SET TAGS ('unit' = {sql_str(meta['unit'])})")
    return out


def pk_statements(c: Contract, fq: str, current_pk: list[str]) -> list[str]:
    """Informational PRIMARY KEY (not enforced; agents use it to understand grain and joins)."""
    if current_pk == c.primary_key:
        return []
    cols = ", ".join(f"`{k}`" for k in c.primary_key)
    return ([f"ALTER TABLE {fq} ALTER COLUMN `{k}` SET NOT NULL" for k in c.primary_key]
            + [f"ALTER TABLE {fq} DROP CONSTRAINT IF EXISTS {pk_name(c)}",
               f"ALTER TABLE {fq} ADD CONSTRAINT {pk_name(c)} PRIMARY KEY ({cols})"])


_COL = re.compile(r"^\s*`?([A-Za-z_][A-Za-z0-9_]*)`?\s+[A-Z]")


def ddl_columns(stmt: str) -> list[str]:
    """Column names from a CREATE TABLE statement (quote-aware split of the column list)."""
    body = stmt[stmt.index("(") + 1: stmt.index(") PARTITIONED BY")]
    parts, buf, quoted = [], "", False
    for ch in body:
        if ch == "'":
            quoted = not quoted
        if ch == "," and not quoted:
            parts.append(buf); buf = ""
        else:
            buf += ch
    parts.append(buf)
    return [m.group(1) for p in parts if (m := _COL.match(p))]


def ddl_table(stmt: str) -> str:
    """'<schema>.<table>' from 'CREATE TABLE IF NOT EXISTS <catalog>.<schema>.<table> ('."""
    fq = stmt.split("EXISTS", 1)[1].split("(", 1)[0].strip()
    return ".".join(fq.split(".")[-2:])
