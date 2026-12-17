"""The research skills agree: the markers, freeze lines, stages and handoffs one skill writes are the ones another reads."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from strandly import research

SKILLS = research.skills()
DOCS = " ".join((Path(__file__).resolve().parents[3] / "docs" / "research-lab.md").read_text().split())


def _flat(skill: str, name: str = "SKILL.md") -> str:
    return " ".join((SKILLS / skill / name).read_text().split())


STUDY, MEETING, REVIEW, REFRESH = _flat("study"), _flat("lab-meeting"), _flat("research-review"), _flat("baseline-refresh")
FREEZE_LINES = ("Freeze: approved at", "Freeze: not approved", "Freeze: none (exploration only)")


@pytest.mark.parametrize(
    "marker",
    ["**Validation jobs**", "**T<n>**", "Budget:", "Question: #<issue>", "Refresh of #", "## Refresh comparison", "⚠ changed"],
)
def test_the_markers_lab_meeting_reads_are_the_markers_study_writes(marker):
    assert marker in MEETING, marker
    assert marker in STUDY, marker


def test_the_study_card_template_carries_the_question_line_lab_meeting_matches():
    template = (SKILLS / "research-intake/assets/templates/STUDY.md").read_text()
    assert re.search(r"^Question: #<issue>\.", template, re.MULTILINE)
    assert "has a line that starts with `Question: #<issue>.`" in MEETING


def test_the_review_freeze_lines_are_the_ones_study_and_lab_meeting_use():
    assert all(f"`{line}" in REVIEW for line in FREEZE_LINES)
    for text in (STUDY, MEETING, DOCS):
        assert "Freeze: approved at" in text and "Freeze: none (exploration only)" in text
    assert "`Verdict: approve`" in MEETING and "`Verdict: approve`" in REVIEW
    # The files that may change after the validation freeze are the same in both skills.
    after = ("RESULTS.md", "NOTEBOOK.md", "FINDINGS.md")
    command = next(b for b in re.findall(r"```bash\n(.*?)```", (SKILLS / "research-review/SKILL.md").read_text(), re.DOTALL))
    assert all(name in command for name in after)
    assert "`studies/<slug>/RESULTS.md`, `studies/<slug>/NOTEBOOK.md` and `FINDINGS.md`" in MEETING


def test_the_stage_names_appear_in_the_docs():
    stages = re.findall(r"^   \| `([a-z, ]+)` \|", (SKILLS / "lab-meeting/SKILL.md").read_text(), re.MULTILINE)
    assert len(stages) == 7 and all(f"`{stage}`" in DOCS for stage in stages)


def test_the_refresh_handoff_matches_the_study_skills_refresh_entry():
    for token in ("`R<n>: rerun of T<m>`", "`Refresh of <F ID>:`", "VALIDATION.md", "## Refresh comparison", "⚠ changed"):
        assert token.strip("`") in STUDY, token
        assert token in REFRESH, token
    assert "refresh entry" in REFRESH and "refresh entry" in STUDY
    assert "Refresh of #<PR> (<slug>)" in REFRESH and "Refresh of #" in STUDY
    # The refresh cut keeps the notebook header, which ends before the first `## T` entry of the template.
    template = (SKILLS / "research-intake/assets/templates/NOTEBOOK.md").read_text()
    header = template.split("\n## ", 1)[0]
    assert "```job" not in header and "\n## T1: " in template


def test_only_study_and_research_review_name_run_job():
    for skill in sorted(p.parent.name for p in SKILLS.glob("*/SKILL.md")):
        text = (SKILLS / skill / "SKILL.md").read_text()
        assert ("run_job" in text) == (skill in {"study", "research-review"}), skill


def _git(repo: Path, *args: str) -> str:
    identity = ["-c", "user.name=lab", "-c", "user.email=lab@example.com", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", "-C", str(repo), *identity, *args], capture_output=True, text=True, check=True).stdout


def test_the_review_command_prints_each_freeze_line(tmp_path):
    (command,) = re.findall(r"```bash\n(.*?)```", (SKILLS / "research-review/SKILL.md").read_text(), re.DOTALL)
    study = tmp_path / "studies" / "demo"
    study.mkdir(parents=True)
    _git(tmp_path, "init", "-q")

    def commit(files: dict[Path, str]) -> str:
        for path, text in files.items():
            path.write_text(text)
        _git(tmp_path, "add", "-A")
        _git(tmp_path, "commit", "-qm", "change")
        return _git(tmp_path, "rev-parse", "HEAD").strip()

    def freeze(validation_sha: str) -> str:
        script = command.replace("<the validation SHA, or empty>", validation_sha).replace("studies/<slug>", "studies/demo")
        return subprocess.run(["sh", "-c", script], cwd=tmp_path, capture_output=True, text=True).stdout.strip()

    commit({study / "STUDY.md": "card\n", study / "NOTEBOOK.md": "# Notebook\n", study / "run.py": "print(1)\n"})
    assert freeze("") == "Freeze: none (exploration only)"
    v = commit({study / "VALIDATION.md": "plan\n", study / "analyze.py": "print(2)\n"})
    assert freeze("") == "Freeze: not approved"  # a proposed validation plan
    assert freeze(v) == f"Freeze: approved at {v}"
    r = commit({study / "RESULTS.md": "results\n", study / "NOTEBOOK.md": "# Notebook\nmore\n", tmp_path / "FINDINGS.md": "rows\n"})
    assert freeze(v) == f"Freeze: approved at {v}"  # results, notebook lines and rows after the freeze
    assert freeze("f" * 40) == "Freeze: not approved"  # a commit outside the PR
    commit({study / "analyze.py": "print(3)\n"})
    assert freeze(v) == "Freeze: not approved"  # an analysis change after the validation jobs
    assert r != v
