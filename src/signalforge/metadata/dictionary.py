"""Render docs/DATA_DICTIONARY.md from contracts/ and metric_views/.

    uv run python src/signalforge/metadata/dictionary.py          # write the file
    uv run python src/signalforge/metadata/dictionary.py --check  # exit 1 if it's out of date

A test runs the --check logic in CI, so the dictionary can never drift from the contracts.
"""
from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__":  # run as a script: make src/ importable (the project isn't installed)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from signalforge.metadata import metric_views as mvm
from signalforge.metadata.contracts import Contract, load_all

ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / "contracts"
METRIC_VIEWS = ROOT / "metric_views"
OUT = ROOT / "docs" / "DATA_DICTIONARY.md"
LAYERS = ["ref", "bronze", "silver", "gold", "quarantine", "ops"]


def _anchor(table: str) -> str:
    return table.replace(".", "")


def _table(c: Contract) -> str:
    lines = [f"## `{c.table}`", "", c.description.strip(), "",
             "| | |", "|---|---|",
             f"| **Grain** | {c.grain} |",
             f"| **`ds` means** | {c.ds} |",
             f"| **Primary key** | `{', '.join(c.primary_key)}` |",
             f"| **Refresh** | {c.refresh} |",
             f"| **Source** | {c.source} |",
             f"| **Tags** | {', '.join(f'`{k}={v}`' for k, v in sorted(c.tags.items()))} |", ""]
    if c.caveats:
        lines += ["**Watch out**", ""] + [f"- {x}" for x in c.caveats] + [""]
    if c.joins:
        lines += ["**Joins**", ""] + [f"- {x}" for x in c.joins] + [""]
    lines += ["| Column | Description | Unit / values | Example |", "|---|---|---|---|"]
    for col, m in c.columns.items():
        unit = m.get("unit") or m.get("values") or ""
        ex = "" if m.get("example") is None else f"`{m['example']}`"
        key = " 🔑" if col in c.primary_key else ""
        lines.append(f"| `{col}`{key} | {' '.join(m['description'].split())} | {unit} | {ex} |")
    lines.append("")
    if c.quality:
        lines += ["**Data quality rules**", "", "| Rule | Check (true = good) | Action | Why |", "|---|---|---|---|"]
        for q in c.quality:
            check = " ".join(q["check"].split()).replace("|", "\\|")
            lines.append(f"| `{q['name']}` | `{check}` | {q['action']} | {' '.join(q['description'].split())} |")
        lines.append("")
    for q in c.example_questions:
        lines += [f"<details><summary><b>Q:</b> {q['question']}</summary>", "", "```sql",
                  q["sql"].rstrip(), "```", "", "</details>", ""]
    return "\n".join(lines)


def _one_line(x) -> str:
    return " ".join(str(x).split()).replace("|", "\\|")


def _metric_view(mv: mvm.MetricView) -> str:
    lines = [f"## `{mv.view}`", "", mv.comment, "",
             "| | |", "|---|---|",
             f"| **Built on** | {', '.join(f'`{t}`' for t in mv.source_tables())} |",
             f"| **Refresh** | {mv.tags.get('refresh', '')} |",
             f"| **Tags** | {', '.join(f'`{k}={v}`' for k, v in sorted(mv.tags.items()))} |", ""]
    if mv.caveats:
        lines += ["**Watch out**", ""] + [f"- {x}" for x in mv.caveats] + [""]
    if mv.cannot_answer:
        lines += ["**Can't answer**", ""] + [f"- {x}" for x in mv.cannot_answer] + [""]
    lines += ["**Dimensions**", "", "| Dimension | Description | Expression | Synonyms |", "|---|---|---|---|"]
    for d in mv.dimensions:
        lines.append(f"| `{d['name']}` | {_one_line(d['comment'])} | `{_one_line(d['expr'])}` | "
                     f"{', '.join(d.get('synonyms') or [])} |")
    lines += ["", "**Measures**", "", "| Measure | Description | Expression | Format |", "|---|---|---|---|"]
    for m in mv.measures:
        fmt = (m.get("format") or {}).get("type", "")
        lines.append(f"| `{m['name']}` | {_one_line(m['comment'])} | `{_one_line(m['expr'])}` | {fmt} |")
    lines.append("")
    for q in mv.example_questions:
        lines += [f"<details><summary><b>Q:</b> {q['question']}</summary>", "", "```sql",
                  q["sql"].rstrip(), "```", "", "</details>", ""]
    return "\n".join(lines)


def render(contracts: list[Contract], metric_views: list[mvm.MetricView] = ()) -> str:
    ordered = sorted(contracts, key=lambda c: (LAYERS.index(c.schema) if c.schema in LAYERS else 99, c.table))
    head = ["# Data dictionary", "",
            "<!-- Generated from contracts/ by `uv run python src/signalforge/metadata/dictionary.py`. Do not edit by hand. -->",
            "",
            "Every table is partitioned daily on `ds` (STRING `YYYY-MM-DD`). The same descriptions, "
            "tags and primary keys are applied to Unity Catalog by the `setup` job, so Genie and other "
            "agents see exactly what is written here.", "",
            "| Table | Grain | `ds` means |", "|---|---|---|"]
    head += [f"| [`{c.table}`](#{_anchor(c.table)}) | {c.grain} | {c.ds} |" for c in ordered]
    body = [_table(c) for c in ordered]
    if metric_views:
        head += ["", "**Metric views** (schema `metrics`, views, so no `ds` partitions of their own): "
                 "dimensions and measures defined once in Unity Catalog. Query them with "
                 "`MEASURE(<measure>)` and `GROUP BY` the dimensions you want.", "",
                 "| Metric view | Built on | Dimensions | Measures |", "|---|---|---|---|"]
        head += [f"| [`{m.view}`](#{_anchor(m.view)}) | {', '.join(f'`{t}`' for t in m.source_tables())} | "
                 f"{len(m.dimensions)} | {len(m.measures)} |" for m in metric_views]
        body += ["# Metric views\n"] + [_metric_view(m) for m in metric_views]
    return "\n".join(head + [""] + body).rstrip() + "\n"


def main(argv: list[str]) -> int:
    text = render(load_all(CONTRACTS), mvm.load_all(METRIC_VIEWS))
    if "--check" in argv:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current.replace("\r\n", "\n") != text:
            print(f"{OUT} is out of date; run: uv run python src/signalforge/metadata/dictionary.py")
            return 1
        print("data dictionary is up to date")
        return 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
