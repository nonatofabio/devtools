"""The research pack's baseline-refresh, writeup and lab-meeting skills, and the weekly job docs show."""

from __future__ import annotations

import json
import re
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


def test_lab_meeting_stages_are_the_ones_the_docs_name():
    stages = re.findall(r"^   \| `([a-z, ]+)` \|", _text("lab-meeting"), re.MULTILINE)
    assert {"awaiting approval", "jobs running", "results under review", "ready to merge"} <= set(stages)
    assert all(f"`{stage}`" in DOCS for stage in stages)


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


# ---- lab-meeting: stages trust only maintainers and the agent's own login (WAVE2-FIX2 J) ---------


def test_the_stage_rules_state_each_condition_of_the_contract():
    skill = " ".join(_text("lab-meeting").split())
    for token in (
        "`admin` or `maintain`", "your own latest comment that starts with **Confirmatory jobs**",
        "when a maintainer's `APPROVED` review is at that SHA", "A comment by any other author",
        "| `jobs running` | The PR has a jobs SHA", "| `approved, jobs not started` | A maintainer's `APPROVED` review is at the head SHA |",
        "Your latest review whose commit is the head SHA", "`approve`", "`changes-requested`",
        "any other author never counts", "S equals the jobs SHA", "git merge-base --is-ancestor",
        "lists only `studies/<slug>/RESULTS.md` and `FINDINGS.md`", "never moves the freeze",
        "`isResolved: false`", "No maintainer's latest review",
    ):
        assert token in skill, token


ME, PI, BOB = "example-lab", "example-pi", "example-collaborator"
MAINTAINERS = {PI}
RESULTS_ONLY = ["studies/s/RESULTS.md", "FINDINGS.md"]


def _approved_by_maintainer(pr: dict, sha: str) -> bool:
    return any(r["author"] in MAINTAINERS and r["state"] == "APPROVED" and r["commit"] == sha for r in pr["reviews"])


def _jobs_sha(pr: dict) -> str | None:
    """Step 3's jobs SHA: the agent's own latest Confirmatory jobs comment, at a maintainer-approved SHA."""
    own = [c for c in pr["comments"] if c["author"] == ME and c["body"].startswith("**Confirmatory jobs**")]
    sha = own[-1]["body"].split()[-1] if own else None
    return sha if sha and _approved_by_maintainer(pr, sha) else None


def _ready(pr: dict) -> bool:
    """The Ready to merge conditions in lab-meeting/SKILL.md, with rule G for the freeze."""
    own = [r for r in pr["reviews"] if r["author"] == ME and r["commit"] == pr["head"]]
    m = re.search(r"Freeze: approved at ([0-9a-f]+)", own[-1]["body"]) if own else None
    if not m or not re.search(r"^Verdict: approve\b", own[-1]["body"], re.MULTILINE):
        return False
    latest = {}
    for r in pr["reviews"]:
        if r["author"] in MAINTAINERS and r["state"] in ("APPROVED", "CHANGES_REQUESTED"):
            latest[r["author"]] = r["state"]
    freeze = m.group(1)
    return (
        freeze == _jobs_sha(pr) and freeze in pr["ancestors"] and set(pr["changed_since"][freeze]) <= set(RESULTS_ONLY)
        and not pr["unresolved"] and "CHANGES_REQUESTED" not in latest.values()
    )


def _stage(pr: dict) -> str:
    when = {
        "ready to merge": _ready,
        "results under review": lambda p: "studies/s/RESULTS.md" in p["files"],
        "jobs running": lambda p: _jobs_sha(p) is not None,
        "approved, jobs not started": lambda p: _approved_by_maintainer(p, p["head"]),
        "awaiting approval": lambda p: True,
    }
    stages = re.findall(r"^   \| `([a-z, ]+)` \|", _text("lab-meeting"), re.MULTILINE)
    assert stages == list(when)  # the first matching row wins, in this order
    return next(name for name in stages if when[name](pr))


def _review(author: str, state: str, commit: str, body: str = "") -> dict:
    return {"author": author, "state": state, "commit": commit, "body": body}


JOBS = {"author": ME, "body": "**Confirmatory jobs** at aaa"}
PI_AT_AAA = _review(PI, "APPROVED", "aaa")
OWN = _review(ME, "COMMENTED", "bbb", "Verdict: approve\nFreeze: approved at aaa")


def _pr(**change) -> dict:
    pr = {
        "head": "bbb", "ancestors": {"aaa", "bbb"}, "files": RESULTS_ONLY, "unresolved": False, "comments": [JOBS],
        "changed_since": {"aaa": RESULTS_ONLY, "bbb": []}, "reviews": [PI_AT_AAA, OWN],
    }
    pr.update(change)
    return pr


PREREG_ONLY = {"files": ["studies/s/PREREG.md"], "head": "aaa", "ancestors": {"aaa"}}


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
        # The Freeze line names a commit other than the jobs SHA.
        ({"reviews": [PI_AT_AAA, _review(PI, "APPROVED", "bbb"), {**OWN, "body": "Verdict: approve\nFreeze: approved at bbb"}]}, "results under review"),
        ({"comments": [{**JOBS, "author": BOB}]}, "results under review"),  # a foreign jobs comment
        ({"changed_since": {"aaa": [*RESULTS_ONLY, "studies/s/analyze.py"]}}, "results under review"),
        ({"unresolved": True}, "results under review"),
        # A maintainer's latest decision requests changes; a later comment-only review does not clear it.
        ({"reviews": [PI_AT_AAA, OWN, _review(PI, "CHANGES_REQUESTED", "bbb"), _review(PI, "COMMENTED", "bbb")]}, "results under review"),
        ({**PREREG_ONLY, "reviews": [PI_AT_AAA]}, "jobs running"),
        # A foreign Confirmatory jobs comment, or the agent's own at a SHA no maintainer approved.
        ({**PREREG_ONLY, "reviews": [], "comments": [{**JOBS, "author": BOB}]}, "awaiting approval"),
        ({**PREREG_ONLY, "reviews": [_review(BOB, "APPROVED", "aaa")]}, "awaiting approval"),
        ({**PREREG_ONLY, "reviews": [PI_AT_AAA], "comments": []}, "approved, jobs not started"),
        ({**PREREG_ONLY, "reviews": [_review(BOB, "APPROVED", "aaa")], "comments": []}, "awaiting approval"),  # a foreign approval
        ({**PREREG_ONLY, "reviews": [], "comments": []}, "awaiting approval"),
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
