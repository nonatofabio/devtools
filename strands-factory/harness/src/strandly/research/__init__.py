"""The research skill pack: a profile selects it with ``"skill_packs": ["strandly.research:skills"]``.

Standard library only: the Schedules Lambda imports skill packs without the Strands SDK.
"""
from __future__ import annotations

from pathlib import Path

_HERE = Path(__file__).resolve().parent


def skills() -> Path:
    """The pack's directory of skill folders."""
    return _HERE / "skills"


def persona() -> str:
    """The lab persona, Markdown that replaces the Strands-specific persona text."""
    return (_HERE / "persona.md").read_text(encoding="utf-8")
