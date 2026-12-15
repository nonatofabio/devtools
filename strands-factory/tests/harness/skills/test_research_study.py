"""The study skill: its checks and commands run for real, its tool calls name the real tools'
parameters, its goals hold its gates, and the critic never gets ``run_job``."""

from __future__ import annotations

import asyncio
import json
import re
import shlex
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fake_schedules import FakeDynamoDB, FakeScheduler
from strandly import research
from strandly.core.context import RUN_CONTEXT_STATE_KEY, RuntimeContext
from strandly.ops.schedules.checks import MAX_LIFETIME
from strandly.ops.schedules.service import ScheduleService
from strandly.ops.schedules.store import JobStore
from strandly.ops.schedules.timer import JobTimer, TimerSettings
from strandly.ops.watches.host import Host
from strandly.ops.watches.runner import CheckResult, run_check
from strandly.plugins.goal import CRITIC_EXCLUDED_TOOLS
from strandly.tools.run_job import RUN_JOB_TOOL_NAME, make_run_job
from strandly.tools.schedule import SCHEDULE_TOOL_NAME, make_schedule_tool

STUDY = research.skills() / "study"
SKILL = (STUDY / "SKILL.md").read_text()
GOALS = (STUDY / "GOALS.md").read_text()
REVIEW = (research.skills() / "research-review" / "SKILL.md").read_text()
TEMPLATES = research.skills() / "research-intake" / "assets" / "templates"
REVIEW_CHECK, JOBS_CHECK = re.findall(r"```python\n(.*?)```", SKILL, re.DOTALL)
DOCS = Path(__file__).resolve().parents[3] / "docs"
JOBS = ["lab-dev-abc1234-primary", "lab-dev-abc1234-replication"]
HEAD, PUSHED = "a" * 40, "b" * 40
NOW = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)
SID = "slack-T1-D0AAA-1791234567.000100"
SLACK = {"slackChannelId": "D0AAA", "slackUserId": "U0PI", "slackThreadTs": "1791234567.000100",
         "triggerSource": "slack:U0PI", "prompt": "run the study", "sessionId": SID}


def _bash(text: str) -> list[str]:
    """The skill's ```bash blocks, dedented."""
    return [textwrap.dedent(body) for _, body in re.findall(r"^( *)```bash\n(.*?)^\1```", text, re.M | re.S)]


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_the_critic_never_gets_run_job():
    assert RUN_JOB_TOOL_NAME in CRITIC_EXCLUDED_TOOLS


def _params(tool: Any) -> set[str]:
    return set(tool.tool_spec["inputSchema"]["json"]["properties"])


def test_every_tool_call_in_the_skill_names_real_parameters():
    tools = {
        RUN_JOB_TOOL_NAME: _params(make_run_job(None, None, lambda service: None)),
        SCHEDULE_TOOL_NAME: _params(make_schedule_tool(RuntimeContext(), lambda: None)),
    }
    calls = re.findall(r"`(run_job|schedule)\((.*?)\)`", SKILL)
    assert {name for name, _ in calls} == set(tools)
    for name, args in calls:
        assert set(re.findall(r"(\w+)=", args)) <= tools[name], (name, args)
    actions = {re.findall(r'action="(\w+)"', args)[0] for name, args in calls if name == RUN_JOB_TOOL_NAME}
    assert actions == {"start", "status"}


def _review_check() -> str:
    code = REVIEW_CHECK.replace("OWNER/REPO", "example-org/lab-program").replace("NUMBER", "7")
    return code.replace("YOUR_LOGIN", "example-lab")


def _serve(monkeypatch: Any, reviews: list[dict[str, Any]]) -> dict[str, Any]:
    pages: dict[str, Any] = {
        "/pulls/7": {"state": "open", "merged": False, "draft": False, "head": {"sha": HEAD}},
        "/check-runs": {"check_runs": []},
        "/status": {"statuses": []},
        "/reviews": reviews,
        "/issues/7/comments": [{"id": 1, "user": {"login": "example-lab"}}],
        "/pulls/7/comments": [],
    }
    monkeypatch.setattr(
        Host, "_github_sync", lambda self, url: next(v for k, v in pages.items() if url.split("?")[0].endswith(k))
    )
    return pages


def _run(code: str, state: dict[str, Any]) -> CheckResult:
    result = asyncio.run(run_check(code, state, Host(github_token=None, managed_owners=["example-org"])))
    assert result.error is None
    return result


def test_the_review_check_wakes_on_others_activity_and_names_an_approval_at_the_head(monkeypatch):
    code = _review_check()
    pages = _serve(monkeypatch, [])
    armed = _run(code, {})
    assert not armed.fire  # the agent's own comment wakes no one
    pages["/reviews"] = [{"id": 5, "user": {"login": "pi"}, "state": "COMMENTED", "commit_id": HEAD}]
    comment = _run(code, armed.state)
    assert comment.fire and not comment.done and comment.summary == "New review activity from pi (1)"
    pages["/reviews"] = [*pages["/reviews"], {"id": 6, "user": {"login": "pi"}, "state": "APPROVED", "commit_id": HEAD}]
    approved = _run(code, comment.state)
    assert approved.fire and not approved.done and f"APPROVED at head {HEAD} by pi" in approved.summary
    assert not _run(code, approved.state).fire
    # A push moves the head: the old approval names nothing, and the agent's own review wakes no one.
    pages["/pulls/7"] = {**pages["/pulls/7"], "head": {"sha": PUSHED}}
    own = {"id": 7, "user": {"login": "example-lab"}, "state": "COMMENTED", "commit_id": PUSHED}
    pages["/reviews"] = [*pages["/reviews"], own]
    assert not _run(code, approved.state).fire
    pages["/pulls/7"] = {**pages["/pulls/7"], "state": "closed", "merged": True}
    merged = _run(code, approved.state)
    assert merged.fire and merged.done and merged.summary == "The PR was merged."


def test_an_approval_present_when_the_review_check_is_armed_is_handled_in_that_turn(monkeypatch):
    _serve(monkeypatch, [{"id": 6, "user": {"login": "pi"}, "state": "APPROVED", "commit_id": HEAD}])
    service = ScheduleService(
        JobStore(FakeDynamoDB(), "strandly-test-schedules"),
        JobTimer(FakeScheduler(clock=lambda: NOW), TimerSettings("t-jobs", "arn:fn", "arn:role"), clock=lambda: NOW),
        clock=lambda: NOW, config=object(), sleep=lambda _s: None,
    )
    tool = make_schedule_tool(
        RuntimeContext(session_id=SID), lambda: service,
        check_host=lambda: Host(github_token="sandbox-token", managed_owners=["example-org"]),
    )
    out = tool(
        tool_context=SimpleNamespace(invocation_state={RUN_CONTEXT_STATE_KEY: RuntimeContext(event=SLACK, session_id=SID)}),
        action="create", name="study lab-program#7 review", check=_review_check(), when="rate(15 minutes)",
        expires_at=(NOW + MAX_LIFETIME).isoformat(), max_fires=50,
    )
    assert out["status"] == "success" and "Its first run fired" in out["content"][0]["text"]
    (job,) = [j for j in service.list_jobs() if j.is_check]
    # The kept state has seen the approval, so no later run reports it: only this turn can act on it.
    assert not _run(_review_check(), job.check.state).fire
    assert "When a `schedule` create result says `Its first run fired`" in _flat(SKILL)
    assert "`Its first run fired` was handled in the same turn" in _flat(GOALS)


class FakeSageMaker:
    def __init__(self, jobs: dict[str, dict[str, str]]) -> None:
        self.jobs = jobs

    def describe_training_job(self, TrainingJobName: str) -> dict[str, Any]:  # noqa: N803 - boto3's name
        return {"TrainingJobName": TrainingJobName, "SecondaryStatus": "Training", **self.jobs[TrainingJobName]}


def test_the_jobs_check_wakes_once_when_every_job_has_ended():
    code = JOBS_CHECK.replace('["JOB_1", "JOB_2"]', json.dumps(JOBS))
    assert code != JOBS_CHECK
    fake = FakeSageMaker({JOBS[0]: {"TrainingJobStatus": "Completed"}, JOBS[1]: {"TrainingJobStatus": "InProgress"}})

    def run() -> CheckResult:
        host = Host(github_token=None, managed_owners=[], job_prefix="lab-dev-", sagemaker=lambda: fake)
        result = asyncio.run(run_check(code, {}, host))
        assert result.error is None
        return result

    running = run()
    assert not running.fire and not running.done
    fake.jobs[JOBS[1]] = {"TrainingJobStatus": "Failed", "FailureReason": "AlgorithmError: run.py exited with 1"}
    ended = run()
    assert ended.fire and ended.done
    assert ended.summary == f"{JOBS[0]} ended Completed\n{JOBS[1]} ended Failed: AlgorithmError: run.py exited with 1"


def _expiry(minutes: int) -> timedelta:
    """How far ahead the skill's expiry command puts a check for ``minutes`` of job runtime."""
    (command,) = [b for b in _bash(SKILL) if b.startswith("python3 -c")]
    argv = shlex.split(command.replace("<minutes>", str(minutes)))
    before = datetime.now(timezone.utc)
    out = subprocess.run([sys.executable, *argv[1:]], capture_output=True, text=True, check=True).stdout
    return datetime.fromisoformat(out.strip()) - before


def test_the_jobs_check_expiry_follows_the_runtime_caps():
    minute = timedelta(minutes=1)
    assert abs(_expiry(60) - timedelta(minutes=60 + 24 * 60)) < minute  # the runtime cap plus one day
    assert abs(_expiry(18720) - MAX_LIFETIME) < minute  # the longest block the skill allows still fits
    assert abs(_expiry(30000) - MAX_LIFETIME) < minute  # never past what a check job may last
    assert timedelta(minutes=18720) == MAX_LIFETIME - timedelta(days=1)
    assert "Refuse any `max_runtime_minutes` above 18720 (13 days)" in _flat(SKILL)
    assert "no `max_runtime_minutes` above 18720" in _flat(GOALS)


H1 = {"verdict": "supported", "estimate": 0.042, "interval": [0.011, 0.073], "rule": "lower bound > 0"}
PRIMARY = {"H1": H1, "H2": {**H1, "verdict": "not supported"}}


def _combine(tmp_path: Path, *specs: Any, ids: str = "H1 H2") -> tuple[int, list[str]]:
    """Run the skill's combining command with the preregistered ``ids`` over one verdicts.json per
    spec (``None``: no file). Returns the exit code and the hypothesis lines."""
    (command,) = [b for b in _bash(SKILL) if b.startswith("python3 - ")]
    code = command.split("<<'EOF'\n", 1)[1].rsplit("EOF", 1)[0]
    paths = []
    for i, hypotheses in enumerate(specs):
        path = tmp_path / f"spec{i}" / "verdicts.json"
        path.parent.mkdir(parents=True)
        if hypotheses is not None:
            path.write_text(json.dumps({"hypotheses": hypotheses}))
        paths.append(str(path))
    run = subprocess.run([sys.executable, "-", ids, *paths], input=code, capture_output=True, text=True)
    lines = run.stdout.splitlines()
    assert [line.split(" ", 1)[0] for line in lines[: len(paths)]] == paths  # one check line per file
    return run.returncode, lines[len(paths):]


def test_a_primary_replication_disagreement_is_inconclusive(tmp_path):
    replication = {"H1": {**H1, "verdict": "not supported", "estimate": 0.003}, "H2": {**H1, "verdict": "not supported"}}
    assert _combine(tmp_path / "a", PRIMARY, replication) == (0, [
        "H1 inconclusive 0.042 [0.011, 0.073]",  # the specs disagree; the numbers are primary's
        "H2 not supported 0.042 [0.011, 0.073]",
    ])
    assert _combine(tmp_path / "b", PRIMARY, None) == (0, [  # a failed replication gives no verdict
        "H1 inconclusive 0.042 [0.011, 0.073]",
        "H2 inconclusive 0.042 [0.011, 0.073]",
    ])
    agreed = (0, ["H1 supported 0.042 [0.011, 0.073]", "H2 not supported 0.042 [0.011, 0.073]"])
    assert _combine(tmp_path / "c", PRIMARY) == agreed
    prereg = _flat((TEMPLATES / "PREREG.md").read_text())
    assert "the `primary` verdict when every other spec gives the same verdict, and `inconclusive` otherwise" in prereg
    assert "holds other hypothesis IDs than this file's counts as giving no verdict" in prereg
    assert "The status follows the combining rule: by default the verdict all specs share, else `inconclusive`" in _flat(GOALS)


def test_only_the_preregistered_hypotheses_are_combined(tmp_path):
    extra = {**PRIMARY, "H99": H1}
    missing = {"H1": H1}
    malformed = {"H1": {**H1, "verdict": "significant"}, "H2": {**H1, "interval": [0.011]}}
    # Every spec emits the same unregistered H99: the deciding spec fails, so no H99 row can follow.
    code, lines = _combine(tmp_path / "b", extra, extra)
    assert code != 0 and lines == []
    for i, other in enumerate((extra, missing, malformed, "not an object")):
        _, lines = _combine(tmp_path / f"c{i}", PRIMARY, other)
        assert lines == ["H1 inconclusive 0.042 [0.011, 0.073]", "H2 inconclusive 0.042 [0.011, 0.073]"], other
    assert "never one for another ID" in _flat(SKILL) and "none for another ID" in _flat(GOALS)


def _git(repo: Path, *args: str) -> str:
    identity = ["-c", "user.name=lab", "-c", "user.email=lab@example.com", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", "-C", str(repo), *identity, *args], capture_output=True, text=True, check=True).stdout


def test_the_freeze_is_the_commit_the_jobs_ran_at(tmp_path):
    (command,) = [b for b in _bash(REVIEW) if "merge-base" in b]
    study = tmp_path / "studies" / "demo"
    study.mkdir(parents=True)
    _git(tmp_path, "init", "-q")

    def commit(files: dict[Path, str]) -> str:
        for path, text in files.items():
            path.write_text(text)
        _git(tmp_path, "add", "-A")
        _git(tmp_path, "commit", "-qm", "change")
        return _git(tmp_path, "rev-parse", "HEAD").strip()

    def freeze(jobs_sha: str, *approved: str) -> str:
        script = (
            command.replace("<the comment's SHA, or empty>", jobs_sha)
            .replace("<every SHA a maintainer approved>", " ".join(approved))
            .replace("studies/<slug>", "studies/demo")
        )
        return subprocess.run(["sh", "-c", script], cwd=tmp_path, capture_output=True, text=True).stdout.strip()

    s = commit({study / "PREREG.md": "plan\n", study / "run.py": "print(1)\n"})
    assert freeze("", s) == s  # before the jobs comment: an approval at the head
    assert freeze("") == ""  # no approval at the head: a proposed plan
    r = commit({study / "RESULTS.md": "results\n", tmp_path / "FINDINGS.md": "rows\n"})
    # S approved, jobs at S, results commit R, then R approved: the freeze stays S.
    assert freeze(s, r, s) == s
    assert freeze(s, r) == ""  # the jobs commit itself must have a maintainer approval
    assert freeze("f" * 40, "f" * 40) == ""  # a commit outside the PR is no freeze
    changed = commit({study / "run.py": "print(2)\n"})
    assert freeze(s, changed, s) == ""  # a code change after the jobs leaves no freeze
    skill = _flat(SKILL)
    assert "first line is `**Confirmatory jobs** at <full approved SHA>`" in skill
    assert "Its TL;DR must say `Freeze: approved at <the SHA in your Confirmatory jobs comment>`" in skill
    assert "with the **Confirmatory jobs** SHA" in _flat(GOALS)
    assert "latest **Confirmatory jobs** comment by your own GitHub login" in _flat(REVIEW)


def _routes() -> dict[str, str]:
    """The skill's "Where you are" table, in order: what the study shows → the next step."""
    section = SKILL.split("## Where you are", 1)[1].split("## Procedure", 1)[0]
    rows = [line.strip("| ").split(" | ") for line in section.splitlines() if line.startswith("| ")]
    return {cells[0]: cells[1] for cells in rows[1:]}


# One predicate per row of the table, keyed by a phrase of the row, over the study's state.
ROW_TESTS = {
    "A merged or closed PR": lambda s: s["closed"],
    "A refresh": lambda s: s["refresh"] and not s["pilot"],
    "No PR yet": lambda s: not s["pr"],
    "RESULTS.md": lambda s: s["results"],
    "Confirmatory jobs": lambda s: s["jobs_comment"],
    "APPROVED review": lambda s: s["approved"],
    "Anything else": lambda s: True,
}


def _route(**state: bool) -> str:
    base = dict.fromkeys(("closed", "refresh", "pilot", "results", "jobs_comment", "approved"), False)
    s = {"pr": True, **base, **state}
    routes = _routes()
    keys = [next(k for k in ROW_TESTS if k in shows) for shows in routes]
    assert keys == list(ROW_TESTS)  # every row has its predicate, in the table's order
    return next(routes[shows] for shows, key in zip(routes, keys, strict=True) if ROW_TESTS[key](s))


def test_an_approved_refresh_runs_its_pilot_before_any_run_job_start():
    refresh = "Step 1's refresh entry. An approval never skips the pilot"
    assert _route(refresh=True, pr=False) == refresh
    assert _route(refresh=True, approved=True) == refresh  # the refresh row comes before approval
    assert _route(refresh=True, approved=True, pilot=True) == "Step 5"  # only after the pilot
    assert _route(approved=True) == "Step 5" and _route(pr=False) == "Step 1"
    skill = _flat(SKILL)
    entry = skill.split("**Refresh entry.**", 1)[1].split("2. **Code.**", 1)[0]
    assert "run step 3, then step 4" in entry and "leads to step 5 only now" in entry
    assert skill.count('run_job(action="start"') == 1 and skill.index('run_job(action="start"') > skill.index("5. **Start")
    assert "or a refresh branch (below)" in skill and "first line is `Refresh of #<N> (<original slug>)`" in skill
    assert "The pilot ran before the PR opened and before any `run_job start`, a refresh's too" in _flat(GOALS)


def test_a_refresh_gets_the_comparison_section():
    skill, results = _flat(SKILL), _flat((TEMPLATES / "RESULTS.md").read_text())
    assert "the template's `## Refresh comparison` section" in skill and "Refresh of <F ID>:" in skill
    assert "## Refresh comparison" in results and "| Hypothesis | Original row | Original | Refresh | Change |" in results
    assert "⚠ changed" in results and "`## Refresh comparison`" in GOALS and "No old row changed" in _flat(GOALS)


def test_the_skill_gives_the_verdicts_schema_the_jobs_docs_give():
    def schema(text: str) -> Any:
        return json.loads(re.findall(r"```json\n(.*?)```", text, re.DOTALL)[0])

    assert schema(SKILL) == schema((DOCS / "research-jobs.md").read_text())


def test_the_goals_check_every_gate_the_skill_sets():
    skill, goals = _flat(SKILL), _flat(GOALS)
    for text in (skill, goals):
        for gate in (
            "APPROVED review",  # no confirmatory start before the approval at the head
            "`run_job start`",
            "only `studies/<slug>/RESULTS.md` and `FINDINGS.md`",
            "deviation",
            "exploratory",
            "`verdicts.json`",
            "row per hypothesis",
            "`research-review`",
        ):
            assert gate.lower() in text.lower(), gate
    assert "Never approve, merge, or push to the default branch" in skill
    assert "never approved, merged or pushed to the default branch" in goals
