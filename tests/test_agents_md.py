"""AGENTS.md is how coding agents find their way around; its pointers must not go stale."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_agents_md_points_at_files_that_exist():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    paths = set(re.findall(r"\]\(([^)#]+)\)", text)) | set(re.findall(r"`((?:docs|notebooks|contracts|src|resources)/[^`<*]+)`", text))
    missing = [p for p in sorted(paths) if not (ROOT / p.split("{")[0]).exists()]
    assert not missing, f"AGENTS.md references missing paths: {missing}"


def test_claude_md_imports_agents_md():
    assert (ROOT / "CLAUDE.md").read_text(encoding="utf-8").strip() == "@AGENTS.md"
