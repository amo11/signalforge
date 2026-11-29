"""Generate the Genie space bundle resource from genie/space.yml, the contracts and the metric views.

    uv run python src/signalforge/genie/space.py          # write resources/genie.space.yml
    uv run python src/signalforge/genie/space.py --check  # exit 1 if it's out of date

Nothing about the space is configured by hand in the UI: the bundle deploys this resource to dev
and prod, with `${var.catalog}` in every table name and SQL statement.
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

if __name__ == "__main__":  # run as a script: make src/ importable (the project isn't installed)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import yaml

from signalforge.metadata import contracts as mc
from signalforge.metadata import metric_views as mvm

ROOT = Path(__file__).resolve().parents[3]
SPACE = ROOT / "genie" / "space.yml"
OUT = ROOT / "resources" / "genie.space.yml"
CATALOG = "${var.catalog}"
RESOURCE_KEY = "signalforge"
MIN_BENCHMARKS = 10
_REF = re.compile(r"(?<![\w.`])([a-z_]+)\.([a-z0-9_]+)\b")


def _id(*parts: str) -> str:
    """Stable 32-hex id, so regenerating an unchanged space produces an identical file."""
    return hashlib.md5("\x1f".join(parts).encode("utf-8")).hexdigest()


def _lines(text: str) -> list[str]:
    """Genie stores text as a list of strings that it concatenates; one string per block keeps
    the generated YAML readable (rendered as a | block)."""
    return [text.strip() + "\n"]


class _Dumper(yaml.SafeDumper):
    pass


def _str(dumper, s: str):
    return dumper.represent_scalar("tag:yaml.org,2002:str", s, style="|" if "\n" in s else None)


_Dumper.add_representer(str, _str)


def load_space(path: Path = SPACE) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def known_objects(contracts: dict[str, mc.Contract], views: dict[str, mvm.MetricView]) -> set[str]:
    return set(contracts) | set(views)


def table_refs(sql: str, known: set[str]) -> set[str]:
    """'<schema>.<table>' names of SignalForge objects an (unqualified) SQL statement reads."""
    return {f"{s}.{t}" for s, t in _REF.findall(sql) if f"{s}.{t}" in known}


def qualify(sql: str, known: set[str]) -> str:
    return _REF.sub(lambda m: f"{CATALOG}.{m.group(0)}" if m.group(0) in known else m.group(0), sql.strip())


def examples(space: dict, contracts: dict[str, mc.Contract], views: dict[str, mvm.MetricView]) -> list[dict]:
    """Every example question of the space's tables and metric views, in the space's table order."""
    out = []
    for t in space["tables"]:
        src = views[t].example_questions if t in views else contracts[t].example_questions
        out += [{"question": q["question"].strip(), "sql": q["sql"], "from": t} for q in src]
    return out


def instructions_text(space: dict, views: dict[str, mvm.MetricView]) -> str:
    text = space["instructions"].strip()
    limits = [(t, views[t].cannot_answer) for t in space["tables"] if t in views and views[t].cannot_answer]
    if limits:
        text += "\n\n## What the metric views can't answer\n"
        for t, items in limits:
            text += f"- {t}: " + " ".join(" ".join(x.split()) for x in items) + "\n"
    return text


def serialized_space(space: dict, contracts: dict[str, mc.Contract], views: dict[str, mvm.MetricView]) -> dict:
    known = known_objects(contracts, views)
    tables = []
    for t in sorted(space["tables"]):
        entry = {"identifier": f"{CATALOG}.{t}"}
        cols = (space.get("entity_matching") or {}).get(t)
        if cols:
            entry["column_configs"] = [{"column_name": c, "enable_format_assistance": True,
                                        "enable_entity_matching": True} for c in sorted(cols)]
        tables.append(entry)
    ex = [{"id": _id("example", e["question"]), "question": [e["question"]],
           "sql": _lines(qualify(e["sql"], known))} for e in examples(space, contracts, views)]
    bench = [{"id": _id("benchmark", b["question"]), "question": [b["question"].strip()],
              "answer": [{"format": "SQL", "content": _lines(qualify(b["sql"], known))}]}
             for b in space["benchmarks"]]
    return {
        "version": 2,
        "config": {"sample_questions": sorted(
            [{"id": _id("sample", q), "question": [q]} for q in space["sample_questions"]], key=lambda x: x["id"])},
        "data_sources": {"tables": tables},
        "instructions": {
            "text_instructions": [{"id": _id("instructions"), "content": _lines(instructions_text(space, views))}],
            "example_question_sqls": sorted(ex, key=lambda x: x["id"]),
        },
        "benchmarks": {"questions": sorted(bench, key=lambda x: x["id"])},
    }


def render(space: dict, contracts: dict[str, mc.Contract], views: dict[str, mvm.MetricView]) -> str:
    resource = {"resources": {"genie_spaces": {RESOURCE_KEY: {
        "title": space["title"],
        "description": " ".join(space["description"].split()),
        "warehouse_id": "${var.warehouse_id}",
        "serialized_space": serialized_space(space, contracts, views),   # YAML here; the CLI sends JSON
        "permissions": [{"group_name": "users", "level": "CAN_RUN"}],
    }}}}
    head = ("# Generated from genie/space.yml, contracts/ and metric_views/ by\n"
            "# `uv run python src/signalforge/genie/space.py`. Do not edit by hand.\n")
    return head + yaml.dump(resource, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=10_000)


def _norm(q: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", q.lower()).strip()


def problems(space: dict, contracts: dict[str, mc.Contract], views: dict[str, mvm.MetricView]) -> list[str]:
    out = []
    known = known_objects(contracts, views)
    tables = set(space.get("tables") or [])
    for key in ("title", "description", "instructions"):
        if not str(space.get(key, "")).strip():
            out.append(f"missing {key}")
    for t in space.get("tables") or []:
        if t not in known:
            out.append(f"table {t} has no contract or metric view")
    if out:
        return out
    for t, cols in (space.get("entity_matching") or {}).items():
        if t not in tables:
            out.append(f"entity_matching: {t} is not in tables")
        elif t in contracts:
            out += [f"entity_matching: {t}.{c} is not a column" for c in cols if c not in contracts[t].columns]
    ex = examples(space, contracts, views)
    for e in ex:
        extra = table_refs(e["sql"], known) - tables
        if extra:
            out.append(f"example {e['question']!r} (from {e['from']}) reads {sorted(extra)}, not in the space")
    taken = {_norm(e["question"]) for e in ex} | {_norm(q) for q in space.get("sample_questions") or []}
    bench = space.get("benchmarks") or []
    if len(bench) < MIN_BENCHMARKS:
        out.append(f"needs at least {MIN_BENCHMARKS} benchmarks (has {len(bench)})")
    seen = set()
    for b in bench:
        q = _norm(b.get("question", ""))
        if not q or not str(b.get("sql", "")).strip():
            out.append(f"benchmark {b.get('question')!r} needs a question and sql")
        if q in taken:
            out.append(f"benchmark {b['question']!r} repeats an example or sample question (it would test copying)")
        if q in seen:
            out.append(f"duplicate benchmark {b['question']!r}")
        seen.add(q)
        refs = table_refs(str(b.get("sql", "")), known)
        if not refs:
            out.append(f"benchmark {b.get('question')!r} reads no SignalForge table")
        elif refs - tables:
            out.append(f"benchmark {b['question']!r} reads {sorted(refs - tables)}, not in the space")
    return out


def load_inputs():
    from signalforge.metadata.dictionary import CONTRACTS, METRIC_VIEWS
    contracts = {c.table: c for c in mc.load_all(CONTRACTS)}
    views = {v.view: v for v in mvm.load_all(METRIC_VIEWS)}
    return load_space(), contracts, views


def main(argv: list[str]) -> int:
    space, contracts, views = load_inputs()
    bad = problems(space, contracts, views)
    if bad:
        print("genie/space.yml has problems:\n- " + "\n- ".join(bad))
        return 1
    text = render(space, contracts, views)
    if "--check" in argv:
        current = OUT.read_text(encoding="utf-8").replace("\r\n", "\n") if OUT.exists() else ""
        if current != text:
            print(f"{OUT} is out of date; run: uv run python src/signalforge/genie/space.py")
            return 1
        print("genie space resource is up to date")
        return 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
