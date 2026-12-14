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
from strandly.ops.schedules.checks import MAX_CHECKS_PER_SESSION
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


# ---- baseline-refresh: open the refresh PRs within the conversation's check-job capacity -------------


def _capacity_rule() -> str:
    (rule,) = set(re.findall(r"`(min\([^`]*opened[^`]*\))`", _text("baseline-refresh")))
    assert f"`{rule}`" in _text("baseline-refresh", "GOALS.md")
    return rule


def _capacity(active: int, opened: int) -> int:
    # The rule is the skill's own text, evaluated with no builtins but `min`.
    return eval(_capacity_rule(), {"__builtins__": {}, "min": min}, {"active": active, "opened": opened})


@pytest.mark.parametrize("occupied", range(MAX_CHECKS_PER_SESSION + 1))
def test_refreshes_fit_the_checks_already_armed_in_the_conversation(occupied):
    active, opened = occupied, 0
    while _capacity(active, opened) >= 1:  # rechecked before each PR
        active, opened = active + 1, opened + 1  # the PR's review check is armed now
        assert active + opened <= MAX_CHECKS_PER_SESSION  # ...and each PR's jobs check still fits
    assert opened == min(5, (MAX_CHECKS_PER_SESSION - occupied) // 2)


def test_a_check_armed_between_refresh_prs_lowers_the_rest():
    assert [_capacity(a, 0) for a in (0, 1, 3, 8, 9)] == [5, 4, 3, 1, 0]
    # Two PRs opened, then three unrelated checks: one more PR fits, and all jobs checks still do.
    assert _capacity(2 + 3, 2) == 1 and _capacity(6, 3) == 0


def test_a_refresh_pr_is_a_study_entry_the_review_check_hands_to_study():
    skill = _text("baseline-refresh")
    assert "`study/<refresh slug>`" in skill and "`<slug>-refresh-<version>`" in skill
    assert "`Refresh of #<PR> (<slug>)`" in skill and "first line" in skill
    assert "arm its **Review check**" in skill and "`study <repo>#<n> review`" in skill
    assert "Start no pilot and no job, and write no RESULTS.md or FINDINGS.md row" in skill
    assert "Refresh of #<N> (<original slug>)" in DOCS


# ---- lab-meeting: ready to merge (WAVE2-FIX D) --------------------------------------------------


def _ready_conditions() -> list[str]:
    block = _text("lab-meeting").split("**Ready to merge**, all of these.")[1].split("\n4. ")[0]
    return [" ".join(b.split()) for b in block.split("\n   - ")[1:]]


def test_ready_to_merge_states_each_condition_of_the_contract():
    own, freeze, threads, decisions = _ready_conditions()
    for token in ("Your latest review", "head SHA", "`approve`", "`changes-requested`", "`Freeze:`", "any other author never counts"):
        assert token in own
    for token in ("latest maintainer `APPROVED` review", "ancestor", "git merge-base --is-ancestor", "git diff --name-only", "only `studies/<slug>/RESULTS.md` and `FINDINGS.md`"):
        assert token in freeze
    assert "`isResolved: false`" in threads
    assert "maintainer's latest review" in decisions and "`CHANGES_REQUESTED`" in decisions
    assert "`admin` or `maintain`" in _text("lab-meeting")


ME, PI, BOB = "example-lab", "example-pi", "example-collaborator"
MAINTAINERS = {PI}
RESULTS_ONLY = ["studies/s/RESULTS.md", "FINDINGS.md"]


def _ready(pr: dict) -> bool:
    """WAVE2-FIX D as the four conditions in lab-meeting/SKILL.md."""
    own = [r for r in pr["reviews"] if r["author"] == ME and r["commit"] == pr["head"]]
    m = re.search(r"Freeze: approved at ([0-9a-f]+)", own[-1]["body"]) if own else None
    if not m or not re.search(r"^Verdict: approve\b", own[-1]["body"], re.MULTILINE):
        return False
    approvals = [r for r in pr["reviews"] if r["author"] in MAINTAINERS and r["state"] == "APPROVED" and r["commit"] in pr["ancestors"]]
    latest = {}
    for r in pr["reviews"]:
        if r["author"] in MAINTAINERS and r["state"] in ("APPROVED", "CHANGES_REQUESTED"):
            latest[r["author"]] = r["state"]
    return (
        bool(approvals) and approvals[-1]["commit"] == m.group(1) and set(pr["changed_since"][m.group(1)]) <= set(RESULTS_ONLY)
        and not pr["unresolved"] and "CHANGES_REQUESTED" not in latest.values()
    )


def _stage(pr: dict) -> str:
    when = {
        "ready to merge": _ready,
        "results under review": lambda p: "studies/s/RESULTS.md" in p["files"],
        "jobs running": lambda p: any(c.startswith("**Confirmatory jobs**") for c in p["comments"]),
        "approved, jobs not started": lambda p: any(r["state"] == "APPROVED" and r["commit"] == p["head"] for r in p["reviews"]),
        "awaiting approval": lambda p: True,
    }
    stages = re.findall(r"^   \| `([a-z, ]+)` \|", _text("lab-meeting"), re.MULTILINE)
    assert stages == list(when)  # the first matching row wins, in this order
    return next(name for name in stages if when[name](pr))


def _pr(**change) -> dict:
    review = {"author": ME, "state": "COMMENTED", "commit": "bbb", "body": "Verdict: approve\nFreeze: approved at aaa"}
    pr = {
        "head": "bbb", "ancestors": {"aaa", "bbb"}, "files": RESULTS_ONLY, "unresolved": False,
        "comments": ["**Confirmatory jobs** at aaa"], "changed_since": {"aaa": RESULTS_ONLY, "000": RESULTS_ONLY + ["studies/s/run.py"]},
        "reviews": [{"author": PI, "state": "APPROVED", "commit": "aaa", "body": ""}, review],
    }
    pr.update(change)
    return pr


@pytest.mark.parametrize(
    ("change", "stage"),
    [
        ({}, "ready to merge"),
        # The agent's own review says changes-requested, though it carries a Freeze line.
        ({"reviews": [_pr()["reviews"][0], {**_pr()["reviews"][1], "body": "Verdict: changes-requested\nFreeze: approved at aaa"}]}, "results under review"),
        # Another collaborator's COMMENT review with the same text never counts.
        ({"reviews": [_pr()["reviews"][0], {**_pr()["reviews"][1], "author": BOB}]}, "results under review"),
        # The agent's review is of an older head.
        ({"head": "ccc", "ancestors": {"aaa", "bbb", "ccc"}}, "results under review"),
        # The freeze SHA is not the latest maintainer approval, or code changed after it.
        ({"reviews": [*_pr()["reviews"][:1], {"author": PI, "state": "APPROVED", "commit": "bbb", "body": ""}, _pr()["reviews"][1]]}, "results under review"),
        ({"changed_since": {"aaa": [*RESULTS_ONLY, "studies/s/analyze.py"]}}, "results under review"),
        ({"unresolved": True}, "results under review"),
        # A maintainer's latest decision requests changes; a later comment-only review does not clear it.
        ({"reviews": [*_pr()["reviews"], {"author": PI, "state": "CHANGES_REQUESTED", "commit": "bbb", "body": ""}, {"author": PI, "state": "COMMENTED", "commit": "bbb", "body": ""}]}, "results under review"),
        # A non-maintainer's CHANGES_REQUESTED is not a maintainer decision.
        ({"reviews": [*_pr()["reviews"], {"author": BOB, "state": "CHANGES_REQUESTED", "commit": "bbb", "body": ""}]}, "ready to merge"),
        ({"files": ["studies/s/PREREG.md"], "reviews": [], "comments": ["**Confirmatory jobs** at aaa"]}, "jobs running"),
        ({"files": ["studies/s/PREREG.md"], "reviews": [{"author": PI, "state": "APPROVED", "commit": "bbb", "body": ""}], "comments": []}, "approved, jobs not started"),
        ({"files": ["studies/s/PREREG.md"], "reviews": [], "comments": []}, "awaiting approval"),
    ],
)
def test_only_an_approving_own_review_at_a_valid_freeze_is_ready_to_merge(change, stage):
    assert _stage(_pr(**change)) == stage


# ---- lab-meeting: the window starts at the previous notes (WAVE2-FIX E) ------------------------


def _cutoff(comments: list[dict], now: datetime) -> tuple[datetime, str]:
    """The rule in lab-meeting/SKILL.md step 1."""
    notes = [c for c in comments if c["author"] == ME and c["body"].startswith("# Lab meeting:")]
    return (notes[-1]["created_at"], notes[-1]["url"]) if notes else (now - timedelta(days=7), "first meeting")


def test_the_window_starts_at_the_previous_notes_comment():
    skill = _text("lab-meeting")
    window = skill.split("1. **Window.**")[1].split("\n2. ")[0]
    for token in ("`createdAt` of its latest comment whose author is your login", "starts with `# Lab meeting:`", "7 days before now", '"first meeting"'):
        assert token in " ".join(window.split())
    assert "--since=<cutoff>" in skill and "the 7 days before now" not in skill
    notes = re.search(r"```markdown\n(.*?)```", skill, re.DOTALL).group(1).splitlines()
    assert notes[0].startswith("# Lab meeting:")  # what the next meeting looks for
    assert any(line.startswith("Window: <cutoff>") and "Cutoff:" in line for line in notes)
    assert "post that program's full notes as one comment" in " ".join(skill.split()).lower()
    assert "link each program's notes comment" in skill and "since the previous meeting" in DOCS

    week = timedelta(days=7)

    def mine(days: int, body: str = "# Lab meeting: x") -> dict:
        return {"author": ME, "body": body, "created_at": NOW - timedelta(days=days), "url": f"c{days}"}

    assert _cutoff([], NOW) == (NOW - week, "first meeting")
    assert _cutoff([mine(14)], NOW) == (NOW - 2 * week, "c14")  # a missed week is still covered
    assert _cutoff([mine(7), mine(2)], NOW) == (NOW - timedelta(days=2), "c2")  # an extra meeting moves it
    assert _cutoff([mine(7), mine(1, "thanks"), {**mine(1), "author": BOB}], NOW) == (NOW - week, "c7")


def test_refresh_and_writeup_never_rewrite_a_finding():
    refresh, writeup = _text("baseline-refresh"), _text("writeup")
    assert "Nobody edits an old row" in refresh and "changed no RESULTS.md or FINDINGS.md" in _text("baseline-refresh", "GOALS.md")
    assert "`study`" in refresh and "Never merge" in refresh and "Never merge" in writeup
    assert "`research-review/claims`" in writeup and "No new analysis" in writeup
