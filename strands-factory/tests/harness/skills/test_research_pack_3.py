"""The research pack's baseline-refresh, writeup and lab-meeting skills, and the weekly job docs show."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from strands.vended_plugins.skills import Skill

from fake_schedules import FakeDynamoDB, FakeScheduler
from strandly import research
from strandly.core.context import RUN_CONTEXT_STATE_KEY, SLACK_CHANNEL_KEY, RuntimeContext
from strandly.ops.schedules import dispatch
from strandly.ops.schedules.model import KIND_RECURRING
from strandly.ops.schedules.service import ScheduleService, builtin_skill_names
from strandly.ops.schedules.store import JobStore
from strandly.ops.schedules.timer import JobTimer, TimerSettings
from strandly.tools.schedule import make_schedule_tool

SKILLS = research.skills()
DOCS = (Path(__file__).resolve().parents[3] / "docs" / "research-lab.md").read_text()
NOW = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)
HOME = "C0HOME"
# A request from a home-channel thread, and one from a GitHub mention on the program repository.
SLACK_HOME = {"slackChannelId": HOME, "slackUserId": "U0PI", "slackThreadTs": "1791234567.000100", "triggerSource": "slack:U0PI"}
GITHUB = {
    "triggerSource": "github:@example-pi", "githubUrl": "https://github.com/example-org/lab-program/issues/1",
    "githubUserId": "12345", "githubIssuer": "https://github.com",
}


def _text(skill: str, name: str = "SKILL.md") -> str:
    return (SKILLS / skill / name).read_text()


def _documented_request() -> dict[str, str]:
    block = re.search(r'```json\n(\{"action": "create", "name": "Lab meeting".*?)\n```', DOCS, re.DOTALL)
    assert block, "docs/research-lab.md shows the lab-meeting schedule request"
    return json.loads(block.group(1))


@pytest.mark.parametrize("event", [SLACK_HOME, GITHUB], ids=["home-thread", "github-mention"])
def test_the_documented_request_creates_a_weekly_lab_meeting_with_no_fixed_destination(event, monkeypatch):
    monkeypatch.setenv("STRANDLY_SKILL_PACKS", "strandly.research:skills")
    service = ScheduleService(
        JobStore(FakeDynamoDB(), "strandly-test-schedules"),
        JobTimer(FakeScheduler(clock=lambda: NOW), TimerSettings("g", "arn:fn", "arn:role"), clock=lambda: NOW),
        skills=builtin_skill_names, clock=lambda: NOW, config=object(), sleep=lambda _s: None,
    )
    ctx = RuntimeContext(event=event)
    tool = make_schedule_tool(ctx, lambda: service, home_channel=HOME, allowed_owners=("example-org",))
    out = tool(tool_context=SimpleNamespace(invocation_state={RUN_CONTEXT_STATE_KEY: ctx}), **_documented_request())
    assert out["status"] == "success", out["content"][0]["text"]

    (job,) = service.list_jobs()
    assert (job.kind, job.skill, job.session_mode, job.notify) == (KIND_RECURRING, "lab-meeting", "per-run", None)
    runs = [r.astimezone(ZoneInfo("Europe/London")) for r in job.next_runs(NOW, 3)]
    assert [(r.strftime("%a"), r.hour, r.minute) for r in runs] == [("Mon", 9, 0)] * 3
    assert {b - a for a, b in zip(runs, runs[1:], strict=False)} == {timedelta(days=7)}
    # The run loads the skill, and no notify line tells it where to post: the skill decides.
    assert job.run_prompt().startswith('skills(skill_name="lab-meeting")')
    assert "post your result" not in job.run_prompt()
    assert dispatch.notify_context(job, SimpleNamespace(slack_home_channel=HOME)) == {SLACK_CHANNEL_KEY: HOME}
    assert dispatch.notify_context(job, SimpleNamespace(slack_home_channel=None)) == {}


def test_lab_meeting_posts_where_the_job_sends_it_and_is_read_only_otherwise():
    skill = Skill.from_file(SKILLS / "lab-meeting")
    assert not {"write", "edit", "subagent", "schedule"} & set(skill.allowed_tools or ())
    for text in (_text("lab-meeting"), _text("lab-meeting", "GOALS.md")):
        assert "`notify_team`" in text and "`Lab meeting`" in text


STAGES = [
    "changes requested", "ready to merge", "results under review", "validation running", "validation approved, jobs not started",
    "validation awaiting approval", "exploring", "awaiting approval",
]


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_lab_meeting_stages_are_the_ones_the_goals_and_docs_name():
    assert re.findall(r"^   \| `([a-z, ]+)` \|", _text("lab-meeting"), re.MULTILINE) == STAGES
    meeting = DOCS.split("## Weekly lab meeting")[1]
    assert re.findall(r"^\| `([a-z, ]+)` \|", meeting, re.MULTILINE) == STAGES  # the same order in the docs
    goals = _flat(_text("lab-meeting", "GOALS.md"))
    assert all(f"`{stage}`" in goals for stage in STAGES)


def test_lab_meeting_reads_the_markers_study_and_writeup_write():
    meeting, refresh = _text("lab-meeting"), _text("baseline-refresh")
    # `study` step 7 writes the refresh comparison (WAVE2-FIX C); baseline-refresh names that contract.
    for marker in ("## Refresh comparison", "⚠ changed"):
        assert marker in refresh and marker in meeting
    assert "⚠ UNSUPPORTED" in _text("writeup") and "⚠ UNSUPPORTED" in _text("writeup", "GOALS.md")
    assert "⚠ UNSUPPORTED" in meeting


# ---- baseline-refresh: one branch per request, handed to `study` (WAVE2-FIX2 I) ----------------


def test_baseline_refresh_pushes_one_branch_and_hands_it_to_study_without_a_pr_or_check():
    skill, goals = _text("baseline-refresh"), _text("baseline-refresh", "GOALS.md")
    # It cannot open a PR's review wait or arm a check: no schedule tool, and the text forbids both.
    assert "schedule" not in set(Skill.from_file(SKILLS / "baseline-refresh").allowed_tools or ())
    assert "schedule(" not in skill and "`study <repo>#<n>" not in skill
    assert "Open no PR, request no review, and arm no check" in skill
    assert "opened no PR, requested no review, armed no check" in goals
    assert "`study/<refresh slug>`" in skill and "`<slug>-refresh-<version>`" in skill
    assert "`Refresh of #<PR> (<slug>)`" in skill and "first line" in skill
    assert "Load `study` with `skills`" in skill and "same turn" in goals
    assert "At most one study was refreshed" in goals and "ask which one, and stop" in skill
    assert "capacity" not in (skill + goals).lower()
    assert "Refresh of #<N> (<original slug>)" in DOCS and "opens no PR" in DOCS
    # The search covers every file that can pin a version, and the study PR is the merged one.
    for glob in ("studies/*/STUDY.md", "studies/*/NOTEBOOK.md", "studies/*/VALIDATION.md",
                 "studies/*/requirements.txt", "studies/*/*.py"):
        assert glob in skill, glob
    assert "is:pr is:merged head:study/<slug>" in skill and "PREREG" not in skill + goals


def test_the_refresh_copy_changes_only_the_pins_and_cuts_the_notebook(tmp_path):
    skill = _text("baseline-refresh")
    (cut,) = re.findall(r"`(sed -i '/\^## /,\$d' studies/<refresh slug>/NOTEBOOK\.md)`", skill)
    old, new = tmp_path / "studies" / "demo", tmp_path / "studies" / "demo-refresh-3-0-0"
    old.mkdir(parents=True)
    (old / "STUDY.md").write_text("# Study: demo\n\nQuestion: #1.\n")
    (old / "NOTEBOOK.md").write_text("# Notebook: demo\n\nAdd lines only.\n\n## T1: first\n\n```job t1\n{}\n```\n")
    (old / "RESULTS.md").write_text("results\n")
    (old / "requirements.txt").write_text("datasets==2.0.0\n")
    subprocess.run(["cp", "-r", str(old), str(new)], check=True)
    (new / "RESULTS.md").unlink()
    subprocess.run(["sh", "-c", cut.replace("studies/<refresh slug>", str(new.relative_to(tmp_path)))], cwd=tmp_path, check=True)
    (new / "requirements.txt").write_text("datasets==3.0.0\n")
    (new / "STUDY.md").write_text("Refresh of #7 (demo)\n" + (old / "STUDY.md").read_text())
    assert (new / "NOTEBOOK.md").read_text() == "# Notebook: demo\n\nAdd lines only.\n\n"  # no test, no job block
    diff = subprocess.run(["diff", "-r", str(old), str(new)], capture_output=True, text=True).stdout
    changed = [line for line in diff.splitlines() if line[:2] in ("< ", "> ")]
    assert "> Refresh of #7 (demo)" in changed and "> datasets==3.0.0" in changed and "< datasets==2.0.0" in changed
    assert "< ## T1: first" in changed and f"Only in {old}: RESULTS.md" in diff


# ---- lab-meeting: stages trust only maintainers and the agent's own login (WAVE2-FIX2 J) ---------


def test_the_stage_rules_state_each_condition_of_the_contract():
    skill = _flat(_text("lab-meeting"))
    for token in (
        "`admin` or `maintain`", "Only maintainers and your own login move a stage",
        "your own latest comment that starts with **Validation jobs**",
        "when a maintainer's review at that SHA still has the state `APPROVED`", "A comment by any other author",
        "A maintainer's **current decision** is their latest review whose state is `APPROVED`, `CHANGES_REQUESTED` or `DISMISSED`",
        "A dismissal or a newer review replaces an older approval", "A `COMMENTED` review changes no decision",
        "A **current approval** is a current decision that is `APPROVED`",
        "| `validation running` | The PR has a validation SHA",
        "| `validation approved, jobs not started` | VALIDATION.md is in the PR and a current approval is at the head SHA |",
        "| `validation awaiting approval` | VALIDATION.md is in the PR |",
        "| `exploring` | A current approval exists, at any commit |",
        "Your latest review whose commit is the head SHA", "`Verdict: approve`", "`Verdict: changes-requested`",
        "any other author never counts", "S equals the validation SHA", "checks that S is an ancestor of the head",
        "- A current approval exists.", "research-review's freeze command",
        "`git diff --no-renames --name-status <S> <head>` shows only `A` or `M` for `studies/<slug>/RESULTS.md`, `studies/<slug>/NOTEBOOK.md` and `FINDINGS.md`",
        "`git diff --numstat` shows 0 deleted lines in NOTEBOOK.md and FINDINGS.md", "`git diff --summary` shows no `mode change`",
        "`Freeze: none (exploration only)`: VALIDATION.md is not in the PR.",
        "`Freeze: void at <S>` or `Freeze: not approved` never counts",
        "| `changes requested` | A maintainer's current decision is `CHANGES_REQUESTED` |",
        "no new job starts until that maintainer approves again or the review is dismissed, and name the maintainer",
        "never moves the freeze", "`isResolved: false`",
        "the first line and the `Budget:` line of your own latest comment that starts with `**T<n>**`",
        "has a line that starts with `Question: #<issue>.`",
    ):
        assert token in skill, token
    assert "Confirmatory" not in skill and "PREREG" not in skill and "run_job" not in skill
    blocked = "no new job starts until that maintainer approves again or the review is dismissed"
    assert blocked in _flat(DOCS).lower() and blocked in _flat(_text("lab-meeting", "GOALS.md"))
    decisions = skill.split("6. **Decisions for the PI.**")[1].split("Every item links")[0]
    for token in ("Approve again, or dismiss the review, for each `changes requested` study",
                  "`awaiting approval` study (STUDY.md and its budget)", "`validation awaiting approval`",
                  "`ready to merge`", "`⚠ changed`", "`⚠ UNSUPPORTED`", "Go or no-go"):
        assert token in decisions, token


ME, PI, CAROL, BOB = "example-lab", "example-pi", "example-co-pi", "example-collaborator"
MAINTAINERS = {PI, CAROL}
AFTER_FREEZE = {"studies/s/RESULTS.md", "studies/s/NOTEBOOK.md", "FINDINGS.md"}


def _current_decisions(pr: dict) -> dict[str, dict]:
    """Each maintainer's latest APPROVED, CHANGES_REQUESTED or DISMISSED review, as run_job counts it."""
    latest: dict[str, dict] = {}
    for r in pr["reviews"]:  # GitHub lists reviews oldest first
        if r["author"] in MAINTAINERS and r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[r["author"]] = r
    return latest


def _current_approval(pr: dict, sha: str | None = None) -> bool:
    """A current approval at ``sha``, or at any commit when ``sha`` is None."""
    return any(r["state"] == "APPROVED" and sha in (None, r["commit"]) for r in _current_decisions(pr).values())


def _validation_sha(pr: dict) -> str | None:
    """Step 3's validation SHA: the agent's own latest Validation jobs comment, at a SHA a maintainer review still approves."""
    own = [c for c in pr["comments"] if c["author"] == ME and c["body"].startswith("**Validation jobs**")]
    sha = own[-1]["body"].split()[-1] if own else None
    approved = any(r["author"] in MAINTAINERS and r["state"] == "APPROVED" and r["commit"] == sha for r in pr["reviews"])
    return sha if sha and approved else None


def _freeze_holds(pr: dict, s: str) -> bool:
    """research-review's freeze command: an ancestor, only A or M on the three paths, no lost line, no mode change."""
    changes = [line.split(" ", 1) for line in pr["changed_since"][s]]
    return (
        s in pr["ancestors"] and all(status in ("A", "M") and path in AFTER_FREEZE for status, path in changes)
        and s not in pr["lost_lines"] and s not in pr["mode_changed"]
    )


def _validation(pr: dict) -> bool:
    return "studies/s/VALIDATION.md" in pr["files"]


def _ready(pr: dict) -> bool:
    """The Ready to merge conditions in lab-meeting/SKILL.md, for both freeze lines."""
    own = [r for r in pr["reviews"] if r["author"] == ME and r["commit"] == pr["head"]]
    body = own[-1]["body"] if own else ""
    if not re.search(r"^Verdict: approve$", body, re.MULTILINE):
        return False
    approved = re.search(r"^Freeze: approved at ([0-9a-f]+)$", body, re.MULTILINE)
    if approved:
        s = approved.group(1)
        frozen = s == _validation_sha(pr) and _freeze_holds(pr, s)
    else:  # a void or not-approved freeze line never counts
        frozen = bool(re.search(r"^Freeze: none \(exploration only\)$", body, re.MULTILINE)) and not _validation(pr)
    return frozen and _current_approval(pr) and not pr["unresolved"]


def _changes_requested(pr: dict) -> bool:
    return any(r["state"] == "CHANGES_REQUESTED" for r in _current_decisions(pr).values())


def _stage(pr: dict) -> str:
    when = {
        "changes requested": _changes_requested,
        "ready to merge": _ready,
        "results under review": lambda p: "studies/s/RESULTS.md" in p["files"],
        "validation running": lambda p: _validation_sha(p) is not None,
        "validation approved, jobs not started": lambda p: _validation(p) and _current_approval(p, p["head"]),
        "validation awaiting approval": _validation,
        "exploring": _current_approval,
        "awaiting approval": lambda p: True,
    }
    assert list(when) == STAGES  # the first matching row wins, in the skill's order
    return next(name for name in STAGES if when[name](pr))


def _review(author: str, state: str, commit: str, body: str = "") -> dict:
    return {"author": author, "state": state, "commit": commit, "body": body}


# A validated study: the PI approved VALIDATION.md at aaa, the jobs ran there, the results came at bbb.
JOBS = {"author": ME, "body": "**Validation jobs** at aaa"}
PI_AT_AAA = _review(PI, "APPROVED", "aaa")
OWN = _review(ME, "COMMENTED", "bbb", "Verdict: approve\nFreeze: approved at aaa")
VALIDATED = ["studies/s/STUDY.md", "studies/s/NOTEBOOK.md", "studies/s/VALIDATION.md", *sorted(AFTER_FREEZE)]


def _pr(**change) -> dict:
    pr = {
        "head": "bbb", "ancestors": {"aaa", "bbb"}, "files": VALIDATED, "unresolved": False, "comments": [JOBS],
        "changed_since": {"aaa": [f"M {p}" for p in sorted(AFTER_FREEZE)], "bbb": []}, "lost_lines": set(),
        "mode_changed": set(), "reviews": [PI_AT_AAA, OWN],
    }
    pr.update(change)
    return pr


# An exploration-only study: the PI approved the study at s0, the agent ran tests up to the head bbb.
EXPLORED = ["studies/s/STUDY.md", "studies/s/NOTEBOOK.md", "studies/s/run.py", "FINDINGS.md"]
PI_AT_S0 = _review(PI, "APPROVED", "s0")
OWN_EXPLORE = _review(ME, "COMMENTED", "bbb", "Verdict: approve\nFreeze: none (exploration only)")
EXPLORE = {"files": EXPLORED, "comments": [{"author": ME, "body": "**T2**: x"}], "reviews": [PI_AT_S0, OWN_EXPLORE]}
PLAN = {"files": ["studies/s/STUDY.md", "studies/s/NOTEBOOK.md"], "head": "aaa", "ancestors": {"aaa"}, "comments": []}
VALIDATION_PLAN = {"files": VALIDATED[:3], "comments": []}


@pytest.mark.parametrize(
    ("change", "stage"),
    [
        ({}, "ready to merge"),
        # A later maintainer approval of the results commit never moves the freeze.
        ({"reviews": [PI_AT_AAA, _review(PI, "APPROVED", "bbb"), OWN]}, "ready to merge"),
        # A non-maintainer's CHANGES_REQUESTED is not a maintainer decision.
        ({"reviews": [PI_AT_AAA, OWN, _review(BOB, "CHANGES_REQUESTED", "bbb")]}, "ready to merge"),
        # The agent's own review says changes-requested, though it carries a Freeze line.
        ({"reviews": [PI_AT_AAA, {**OWN, "body": "Verdict: changes-requested\nFreeze: approved at aaa"}]}, "results under review"),
        # Another collaborator's COMMENT review with the same text never counts.
        ({"reviews": [PI_AT_AAA, {**OWN, "author": BOB}]}, "results under review"),
        ({"head": "ccc", "ancestors": {"aaa", "bbb", "ccc"}}, "results under review"),  # review of an older head
        # The Freeze line names a commit other than the validation SHA.
        ({"reviews": [PI_AT_AAA, _review(PI, "APPROVED", "bbb"), {**OWN, "body": "Verdict: approve\nFreeze: approved at bbb"}]}, "results under review"),
        # A validated study cannot claim the exploration form.
        ({"reviews": [PI_AT_AAA, {**OWN, "body": "Verdict: approve\nFreeze: none (exploration only)"}]}, "results under review"),
        ({"comments": [{**JOBS, "author": BOB}]}, "results under review"),  # a foreign Validation jobs comment
        ({"changed_since": {"aaa": ["M studies/s/RESULTS.md", "M studies/s/analyze.py"]}}, "results under review"),
        ({"unresolved": True}, "results under review"),
        # A void freeze never counts: the agent's own review says so, or the freeze command finds a forbidden change.
        ({"reviews": [PI_AT_AAA, {**OWN, "body": "Verdict: approve\nFreeze: void at aaa"}]}, "results under review"),
        ({"lost_lines": {"aaa"}}, "results under review"),  # a NOTEBOOK.md or FINDINGS.md line went away
        ({"mode_changed": {"aaa"}}, "results under review"),
        ({"changed_since": {"aaa": ["M studies/s/RESULTS.md", "D studies/s/VALIDATION.md"]}}, "results under review"),
        ({"changed_since": {"aaa": ["M studies/s/RESULTS.md", "D FINDINGS.md"]}}, "results under review"),
        ({"changed_since": {"aaa": ["A studies/s/RESULTS.md", "D studies/s/NOTEBOOK.md"]}}, "results under review"),
        # A maintainer's latest decision requests changes. A later comment-only review does not clear it.
        ({"reviews": [PI_AT_AAA, OWN, _review(PI, "CHANGES_REQUESTED", "bbb"), _review(PI, "COMMENTED", "bbb")]}, "changes requested"),
        # Approving again clears it.
        ({"reviews": [PI_AT_AAA, _review(PI, "CHANGES_REQUESTED", "bbb"), _review(PI, "APPROVED", "bbb"), OWN]}, "ready to merge"),
        # A dismissal (GitHub sets the dismissed review's state to DISMISSED) clears the change request, but it
        # is the PI's latest decision too, so no current approval is left and the study cannot be ready to merge.
        ({"reviews": [PI_AT_AAA, _review(PI, "DISMISSED", "bbb"), OWN]}, "results under review"),
        ({"reviews": [PI_AT_AAA, _review(PI, "DISMISSED", "bbb"), _review(CAROL, "APPROVED", "bbb"), OWN]}, "ready to merge"),
        # Exploration only: no VALIDATION.md, the PI approved the study at some commit.
        (EXPLORE, "ready to merge"),
        ({**EXPLORE, "reviews": [_review(BOB, "APPROVED", "s0"), OWN_EXPLORE]}, "awaiting approval"),  # a foreign approval
        ({**EXPLORE, "reviews": [PI_AT_S0, {**OWN_EXPLORE, "author": BOB}]}, "exploring"),
        ({**EXPLORE, "reviews": [PI_AT_S0, {**OWN_EXPLORE, "commit": "s0"}]}, "exploring"),  # review of an older head
        ({**EXPLORE, "reviews": [PI_AT_S0, {**OWN_EXPLORE, "body": "Verdict: approve\nFreeze: approved at s0"}]}, "exploring"),
        # The PI approved the study, then requested changes: no new job starts.
        ({**EXPLORE, "reviews": [PI_AT_S0, OWN_EXPLORE, _review(PI, "CHANGES_REQUESTED", "bbb")]}, "changes requested"),
        ({**PLAN, "reviews": [_review(PI, "CHANGES_REQUESTED", "aaa")]}, "changes requested"),
        ({**PLAN, "reviews": [_review(BOB, "CHANGES_REQUESTED", "aaa")]}, "awaiting approval"),  # not a maintainer
        ({**EXPLORE, "unresolved": True}, "exploring"),
        # APPROVED then DISMISSED: the dismissal replaces the approval, as in run_job.
        ({**PLAN, "reviews": [_review(PI, "DISMISSED", "s0")]}, "awaiting approval"),  # the approval itself dismissed
        ({**PLAN, "reviews": [PI_AT_S0, _review(PI, "DISMISSED", "s1")]}, "awaiting approval"),
        ({**PLAN, "reviews": [PI_AT_S0, _review(PI, "DISMISSED", "s1"), _review(PI, "COMMENTED", "s1")]}, "awaiting approval"),
        ({**PLAN, "reviews": [PI_AT_S0, _review(PI, "DISMISSED", "s1"), _review(PI, "APPROVED", "s2")]}, "exploring"),
        ({**PLAN, "reviews": [PI_AT_S0, _review(PI, "DISMISSED", "s1"), _review(CAROL, "APPROVED", "s1")]}, "exploring"),
        ({**EXPLORE, "reviews": [PI_AT_S0, _review(PI, "DISMISSED", "s1"), OWN_EXPLORE]}, "awaiting approval"),
        # Validation stages.
        ({**VALIDATION_PLAN, "head": "aaa", "comments": [JOBS], "reviews": [PI_AT_AAA]}, "validation running"),
        ({**VALIDATION_PLAN, "head": "aaa", "comments": [{**JOBS, "author": BOB}], "reviews": [PI_AT_AAA]}, "validation approved, jobs not started"),
        ({**VALIDATION_PLAN, "head": "aaa", "reviews": [PI_AT_AAA]}, "validation approved, jobs not started"),
        ({**VALIDATION_PLAN, "head": "aaa", "reviews": [_review(BOB, "APPROVED", "aaa")]}, "validation awaiting approval"),
        # A head approval followed by a dismissal, or by a newer review at another commit, is not current at the head.
        ({**VALIDATION_PLAN, "head": "aaa", "reviews": [PI_AT_AAA, _review(PI, "DISMISSED", "aaa")]}, "validation awaiting approval"),
        ({**VALIDATION_PLAN, "head": "aaa", "reviews": [PI_AT_AAA, PI_AT_S0]}, "validation awaiting approval"),
        # The PI approved the study at s0, not the head that holds VALIDATION.md.
        ({**VALIDATION_PLAN, "head": "aaa", "reviews": [PI_AT_S0]}, "validation awaiting approval"),
        ({**VALIDATION_PLAN, "head": "aaa", "comments": [JOBS], "reviews": [PI_AT_S0]}, "validation awaiting approval"),
        ({**PLAN, "reviews": [PI_AT_S0]}, "exploring"),
        ({**PLAN, "reviews": [_review(BOB, "APPROVED", "aaa")]}, "awaiting approval"),
        ({**PLAN, "reviews": [_review(ME, "APPROVED", "aaa")]}, "awaiting approval"),  # the agent never approves
        ({**PLAN, "reviews": []}, "awaiting approval"),
    ],
)
def test_only_maintainers_and_the_agents_own_login_move_a_study_stage(change, stage):
    assert _stage(_pr(**change)) == stage


# ---- lab-meeting: the window starts at the previous notes on any Lab meeting issue (J) -------------


def _cutoff(issues: list[dict], now: datetime) -> tuple[datetime, str]:
    """The rule in lab-meeting/SKILL.md step 1."""
    notes = sorted(
        (c for i in issues if i["title"] == "Lab meeting" for c in i["comments"]
         if c["author"] == ME and c["body"].startswith("# Lab meeting:")),
        key=lambda c: c["created_at"],
    )
    return (notes[-1]["created_at"], notes[-1]["url"]) if notes else (now - timedelta(days=7), "first meeting")


def test_the_window_starts_at_the_previous_notes_on_any_lab_meeting_issue():
    skill = _text("lab-meeting")
    window = " ".join(skill.split("1. **Window.**")[1].split("\n2. ")[0].split())
    for token in ("open or closed", 'is:issue in:title "Lab meeting"', "on any of them", "author is your login",
                  "starts with `# Lab meeting:`", "7 days before now", '"first meeting"'):
        assert token in window, token
    assert "is:open" not in skill and "--since=<cutoff>" in skill
    notes = re.search(r"```markdown\n(.*?)```", skill, re.DOTALL).group(1).splitlines()
    assert notes[0].startswith("# Lab meeting:")  # what the next meeting looks for
    assert any(line.startswith("Window: <cutoff>") and "Cutoff:" in line for line in notes)
    flat = " ".join(skill.split())
    assert "on the open issue titled exactly `Lab meeting`. None open → create one" in flat
    assert "link each program's notes comment" in skill and "open or closed" in DOCS

    week = timedelta(days=7)

    def mine(days: int, body: str = "# Lab meeting: x") -> dict:
        return {"author": ME, "body": body, "created_at": NOW - timedelta(days=days), "url": f"c{days}"}

    def issue(*comments: dict, title: str = "Lab meeting", state: str = "OPEN") -> dict:
        return {"title": title, "state": state, "comments": list(comments)}

    assert _cutoff([], NOW) == (NOW - week, "first meeting")
    assert _cutoff([issue(mine(14))], NOW) == (NOW - 2 * week, "c14")  # a missed week is still covered
    assert _cutoff([issue(mine(7), mine(2))], NOW) == (NOW - timedelta(days=2), "c2")  # an extra meeting moves it
    assert _cutoff([issue(mine(7), mine(1, "thanks"), {**mine(1), "author": BOB})], NOW) == (NOW - week, "c7")
    # The meeting issue was closed after the last notes; a new open one has none yet.
    assert _cutoff([issue(mine(21), state="CLOSED"), issue()], NOW) == (NOW - 3 * week, "c21")
    assert _cutoff([issue(mine(2), title="Lab meeting notes")], NOW) == (NOW - week, "first meeting")


def test_refresh_and_writeup_never_rewrite_a_finding():
    refresh, writeup = _text("baseline-refresh"), _text("writeup")
    assert "Nobody edits an old row" in refresh and "changed no FINDINGS.md row" in _text("baseline-refresh", "GOALS.md")
    assert "`study`" in refresh and "never merge" in refresh and "Never merge" in writeup
    assert "`research-review/claims`" in writeup and "No new analysis" in writeup


def test_a_writeup_states_each_status_and_never_writes_a_learning_as_validated():
    skill, goals = _flat(_text("writeup")), _flat(_text("writeup", "GOALS.md"))
    for status, verb in (("learning", "the lab's tests showed"), ("supported", "supports"),
                         ("not supported", "did not support"), ("inconclusive", "could not tell")):
        assert f'`{status}` → "{verb}"' in skill, status
    assert "Never write a `learning` as validated" in skill and "a `learning` stated as validated is one" in skill
    assert "never as validated" in goals and "flagged each `learning` stated as validated" in goals
    assert "It flags a `learning` stated as validated" in skill
    claims = _flat(_text("research-review", "assets/roles/claims.md"))
    assert "A `learning` row reads as what the lab's tests showed" in claims and "never as validated" in claims
    assert "never as validated" in _flat(DOCS)
    assert "say which are learnings and which are validated" in _flat(_text("lab-brief"))
    assert "say which rows are learnings and which are validated" in _flat(_text("lab-brief", "GOALS.md"))
