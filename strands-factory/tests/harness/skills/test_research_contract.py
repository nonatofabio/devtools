"""The research skills agree: the markers, freeze lines, stages and handoffs one skill writes are the ones another reads."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from strandly import research

SKILLS = research.skills()
DOCS = " ".join((Path(__file__).resolve().parents[3] / "docs" / "research-lab.md").read_text().split())


def _flat(skill: str, name: str = "SKILL.md") -> str:
    return " ".join((SKILLS / skill / name).read_text().split())


STUDY, MEETING, REVIEW, REFRESH = _flat("study"), _flat("lab-meeting"), _flat("research-review"), _flat("baseline-refresh")
FREEZE_LINES = ("Freeze: approved at", "Freeze: void at", "Freeze: not approved", "Freeze: none (exploration only)")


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
    assert all(f"`{line}" in DOCS for line in FREEZE_LINES) and all(line in MEETING for line in FREEZE_LINES)
    for line in ("`Freeze: approved at <", "`Freeze: void at <S>`", "`Freeze: not approved`", "`Freeze: none (exploration only)`"):
        assert line in STUDY, line
    assert "`Verdict: approve`" in MEETING and "`Verdict: approve`" in REVIEW
    # The files that may change after the validation freeze are the same in both skills.
    after = ("RESULTS.md", "NOTEBOOK.md", "FINDINGS.md")
    command = next(b for b in re.findall(r"```bash\n(.*?)```", (SKILLS / "research-review/SKILL.md").read_text(), re.DOTALL))
    assert all(name in command for name in after)
    assert "`studies/<slug>/RESULTS.md`, `studies/<slug>/NOTEBOOK.md` and `FINDINGS.md`" in MEETING
    # lab-meeting runs research-review's freeze command, and names the checks that command makes.
    assert "research-review's freeze command (`skills/research-review/SKILL.md`, step 1)" in MEETING
    for check in ("git merge-base --is-ancestor", "--no-renames --name-status", "--numstat", "--summary", "mode change"):
        assert check in command, check
    for check in ("--no-renames --name-status", "`git diff --numstat`", "`git diff --summary`", "`mode change`"):
        assert check in MEETING, check


def test_the_stage_names_appear_in_the_docs():
    stages = re.findall(r"^   \| `([a-z, ]+)` \|", (SKILLS / "lab-meeting/SKILL.md").read_text(), re.MULTILINE)
    assert len(stages) == 8 and stages[0] == "changes requested" and all(f"`{stage}`" in DOCS for stage in stages)


def test_the_docs_state_the_stale_approval_prerequisite_and_the_three_sources_of_numbers():
    assert '"Dismiss stale pull request approvals when new commits are pushed" off for a program repository' in DOCS
    for source in ("committed job block, STUDY.md or VALIDATION.md", "cites it as (`<job>` `<file>`)", "comes from `run_job list`"):
        assert source in DOCS, source
    claims = _flat("research-review", "assets/roles/claims.md")
    for source in ("committed job block, STUDY.md or VALIDATION.md", "cited as (`<job>` `<file>`)", "traces to the record"):
        assert source in claims, source


def test_no_prose_semicolons_in_the_skills_this_pack_reads_studies_with():
    owned = ["research-review", "lab-meeting", "baseline-refresh", "writeup", "replicate", "lab-brief"]
    files = [p for skill in owned for p in (SKILLS / skill).rglob("*.md")]
    files.append(Path(__file__).resolve().parents[3] / "docs" / "research-lab.md")
    for path in files:
        prose = re.sub(r"```.*?```", "", path.read_text(), flags=re.DOTALL).replace("TL;DR", "")
        prose = re.sub(r"`[^`]*`", "", prose)
        assert ";" not in prose, f"{path}: {prose[prose.index(';') - 60:prose.index(';') + 20]!r}"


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

    def commit(files: dict[Path, str | None]) -> str:
        for path, text in files.items():
            if text is None:
                path.unlink()
            else:
                path.write_text(text)
        _git(tmp_path, "add", "-A")
        _git(tmp_path, "commit", "-qm", "change", "--allow-empty")
        return _git(tmp_path, "rev-parse", "HEAD").strip()

    def freeze(validation_sha: str) -> str:
        script = command.replace("<the validation SHA, or empty>", validation_sha).replace("studies/<slug>", "studies/demo")
        return subprocess.run(["sh", "-c", script], cwd=tmp_path, capture_output=True, text=True).stdout.strip()

    notebook = "# Notebook\n\n## T1: first\n- Hypothesis: x\n"
    findings = "| ID | Finding |\n|---|---|\n| F1 | old row |\n"
    commit({study / "STUDY.md": "card\n", study / "NOTEBOOK.md": notebook, study / "run.py": "print(1)\n",
            tmp_path / "FINDINGS.md": findings})
    assert freeze("") == "Freeze: none (exploration only)"
    v = commit({study / "VALIDATION.md": "plan\n", study / "analyze.py": "print(2)\n"})
    assert freeze("") == "Freeze: not approved"  # a proposed validation plan
    assert freeze(v) == f"Freeze: approved at {v}"
    # The allowed case: RESULTS.md added and edited, lines added to NOTEBOOK.md and FINDINGS.md.
    commit({study / "RESULTS.md": "results\n", study / "NOTEBOOK.md": notebook + "Jobs: x\n",
            tmp_path / "FINDINGS.md": findings + "| F2 | new row |\n"})
    commit({study / "RESULTS.md": "results, edited\n"})
    assert freeze(v) == f"Freeze: approved at {v}"
    assert freeze("f" * 40) == "Freeze: void at " + "f" * 40  # a commit outside the PR

    def voids(files: dict[Path, str | None], mode: Path | None = None) -> str:
        """Commit one forbidden change, read the freeze line, then revert the change."""
        if mode is not None:
            mode.chmod(0o755)
        bad = commit(files)
        line = freeze(v)
        _git(tmp_path, "revert", "--no-edit", bad)
        assert freeze(v) == f"Freeze: approved at {v}"
        return line

    void = f"Freeze: void at {v}"
    assert voids({study / "VALIDATION.md": None}) == void  # never reads as exploration only
    assert voids({tmp_path / "FINDINGS.md": None}) == void  # a deleted FINDINGS.md
    assert voids({study / "NOTEBOOK.md": None}) == void  # a deleted NOTEBOOK.md
    assert voids({tmp_path / "FINDINGS.md": findings.replace("| F1 | old row |\n", "") + "| F2 | new row |\n"}) == void
    assert voids({study / "NOTEBOOK.md": notebook.replace("- Hypothesis: x", "- Hypothesis: y") + "Jobs: x\n"}) == void
    assert voids({}, mode=study / "NOTEBOOK.md") == void  # a mode-only change: numstat shows 0 0
    assert voids({study / "analyze.py": "print(3)\n"}) == void  # an analysis change after the validation jobs
    assert voids({study / "notes.md": "new\n"}) == void  # any other new path


RECORD = {
    "pr": "example-org/lab-program#7",
    "jobs": [
        {"job": "t1-s1", "phase": "explore", "args": {"seed": 1, "data": "train-v1", "model": "small", "n": 30}},
        {"job": "t2", "phase": "explore", "args": {"seed": [2, 3], "data": "train-v1", "model": "small", "n": 100}},
        {"job": "t3", "phase": "explore", "args": {"seed": 4}},  # data, model and n come from the code
        {"job": "validate", "phase": "validate", "args": {"seed": 101, "data": "heldout-v2", "model": "large", "n": 300}},
    ],
}


HELDOUT = {"seed": 101, "data": "heldout-v2", "model": "large", "n": 300}


@pytest.mark.parametrize(
    ("untouched", "blocks", "printed"),
    [
        (("seed", "101, 102"), [HELDOUT], []),  # new seeds
        (("seed", "101, 102"), [{**HELDOUT, "seed": [101, 102]}], []),
        (("seed", "3, 101"), [HELDOUT], ["t2 3"]),  # a seed inside a list of seeds
        (("data", "heldout-v2"), [HELDOUT], ["t3 no arg"]),  # held-out data, one job takes its data from the code
        (("data", "train-v1"), [{**HELDOUT, "data": "train-v1"}], ["t1-s1 train-v1", "t2 train-v1", "t3 no arg"]),
        (("model", "large"), [HELDOUT], ["t3 no arg"]),  # another model, while seeds and data may stay equal
        (("model", "small"), [{**HELDOUT, "model": "small"}], ["t1-s1 small", "t2 small", "t3 no arg"]),
        (("n", "300"), [HELDOUT], ["t3 no arg"]),  # another operating point
        (("n", "30, 300"), [HELDOUT], ["t1-s1 30", "t3 no arg"]),
        # The declaration does not match the validation: declared seed 101, but validation and T1 both use seed 1.
        (("seed", "101"), [{**HELDOUT, "seed": 1}], ["validation validate 1"]),
        (("seed", "101"), [HELDOUT, {**HELDOUT, "seed": 102}], ["validation validate-2 102"]),  # a second block
        (("seed", "101"), [{"data": "heldout-v2"}], ["validation validate no arg"]),  # read the code default
        (("seed", "101"), [], ["no validation block"]),
    ],
)
def test_the_methods_pass_binds_the_declared_untouched_input_to_validation_and_exploration(tmp_path, untouched, blocks, printed):
    methods = (SKILLS / "research-review/assets/roles/methods.md").read_text()
    (script,) = [body for _, body in re.findall(r"^( *)```python\n(.*?)^\1```", methods, re.M | re.S)]
    (tmp_path / "untouched.py").write_text(textwrap.dedent(script))
    record = {**RECORD, "jobs": [*RECORD["jobs"][:3], {"job": "t1-s1-x", "phase": "validate", "args": {"seed": 1}}]}
    (tmp_path / "record.json").write_text(json.dumps(record))
    arg, values = untouched
    specs = ["validate" if i == 1 else f"validate-{i}" for i in range(1, len(blocks) + 1)]
    body = "".join(
        f"```job {spec}\n{json.dumps({'entrypoint': 'run.py', 'args': args})}\n```\n" for spec, args in zip(specs, blocks, strict=True)
    )
    (tmp_path / "VALIDATION.md").write_text(f"# Validation: demo\n\nUntouched: {arg} = {values}\n\n{body}")
    out = subprocess.run(
        [sys.executable, "untouched.py", arg, values, "record.json", "VALIDATION.md"],
        cwd=tmp_path, capture_output=True, text=True, check=True,
    ).stdout
    assert out.splitlines() == printed  # a validate job in the record is never an exploration job
    flat = " ".join(methods.split())
    assert '`python3 untouched.py <arg> "<values>" <record file> studies/<slug>/VALIDATION.md`' in flat
    assert all(f"`{axis} = " in flat for axis in ("seed", "data", "model", "n"))


def test_the_pin_lines_baseline_refresh_hands_over_are_the_lines_the_study_script_applies(tmp_path):
    fmt = "`Pin: <artifact> <old> -> <new>`"
    assert fmt in REFRESH and fmt in STUDY
    (example,) = re.findall(r"such as `(Pin: [^`]+)`", REFRESH)
    study_md = (SKILLS / "study/SKILL.md").read_text()
    blocks = [textwrap.dedent(b) for _, b in re.findall(r"^( *)```bash\n(.*?)^\1```", study_md, re.M | re.S)]
    (command,) = [b for b in blocks if b.startswith("python3 - <scratch>/pins.txt")]
    script = command.split("<<'EOF'\n", 1)[1].rsplit("EOF", 1)[0]
    artifact, old, new = re.fullmatch(r"Pin: (\S+) (\S+) -> (\S+)", example).groups()
    # The original study pins the artifact in requirements.txt and in its T1 job block.
    original = tmp_path / "studies" / "demo"
    original.mkdir(parents=True)
    block = f'{{"entrypoint": "run.py", "analysis": "summarize.py", "args": {{"seed": 1, "{artifact}": "{old}"}},\n' \
            ' "instance_type": "ml.m5.large", "instance_count": 1, "max_runtime_minutes": 30}\n'
    (original / "STUDY.md").write_text("# Study: demo\n")
    (original / "NOTEBOOK.md").write_text(f"# Notebook: demo\n\n## T1: first\n\n```job t1\n{block}```\n\nWhat we saw: 0.9\n")
    (original / "requirements.txt").write_text(f"{artifact}=={old}\n")
    (original / "RESULTS.md").write_text("results\n")
    # baseline-refresh step 4: copy, drop RESULTS.md, cut the notebook, change only the pin lines.
    refresh = tmp_path / "studies" / "demo-refresh"
    (cut,) = re.findall(r"`(sed -i '/\^## /,\$d' studies/<refresh slug>/NOTEBOOK\.md)`", (SKILLS / "baseline-refresh/SKILL.md").read_text())
    subprocess.run(["cp", "-r", str(original), str(refresh)], check=True)
    (refresh / "RESULTS.md").unlink()
    subprocess.run(["sh", "-c", cut.replace("<refresh slug>", "demo-refresh")], cwd=tmp_path, check=True)
    (refresh / "requirements.txt").write_text(f"{artifact}=={new}\n")
    (refresh / "STUDY.md").write_text("Refresh of #7 (demo)\n# Study: demo\n")
    # The study skill's refresh entry: the handed-over Pin line moves the pin inside the copied block.
    (tmp_path / "pins.txt").write_text(example + "\n")
    argv = [sys.executable, "-", "pins.txt", "studies/demo/NOTEBOOK.md", "studies/demo-refresh", "T1"]
    run = subprocess.run(argv, input=script, cwd=tmp_path, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    notebook = (refresh / "NOTEBOOK.md").read_text()
    assert "## R1: rerun of T1" in notebook and "```job r1\n" in notebook
    (r1,) = re.findall(r"^```job r1\n(.*?)^```", notebook, re.M | re.S)
    assert json.loads(r1)["args"] == {"seed": 1, artifact: new}  # the pin moved inside the copied block


def test_the_untouched_line_the_methods_pass_reads_is_the_line_the_template_and_study_write():
    line = "`Untouched: <arg> = <values>`"
    assert line in STUDY and line in DOCS and line in _flat("research-review", "assets/roles/methods.md")
    template = (SKILLS / "research-intake/assets/templates/VALIDATION.md").read_text()
    (arg,) = re.findall(r"^Untouched: (\w+) = \S", template, re.MULTILINE)
    assert f"`{arg} = " in _flat("research-review", "assets/roles/methods.md")
