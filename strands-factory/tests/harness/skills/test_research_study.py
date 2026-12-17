"""The study skill: its checks and commands run for real, its tool calls name the real tools'
parameters, its goals hold its gates and grade doubt, and the critic never gets ``run_job``."""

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
JOBS = ["lab-dev-abc1234-validate", "lab-dev-abc1234-validate-2"]
HEAD, PUSHED, OLDER = "a" * 40, "b" * 40, "c" * 40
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
    assert actions == {"start", "status", "list"}
    starts = [args for name, args in calls if 'action="start"' in args]
    assert sorted(re.findall(r'phase="(\w+)"', a)[0] for a in starts) == ["explore", "validate"]


def test_each_phase_starts_in_its_own_step_after_its_approval():
    skill = _flat(SKILL)
    explore, validate = 'phase="explore")', 'phase="validate")'
    assert skill.count(explore) == skill.count(validate) == 1
    assert skill.index("5. **Exploration loop.**") < skill.index(explore) < skill.index("6. **Wrap-up.**")
    assert skill.index("**Starts (the approval at the head).**") < skill.index(validate) < skill.index("8. **Validation")
    assert "No `run_job start` before a maintainer approved the study (phase `explore`)" in skill
    assert "approved the head commit that holds VALIDATION.md (phase `validate`)" in skill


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


def test_the_review_check_wakes_on_an_approval_at_any_commit_and_names_it(monkeypatch):
    code = _review_check()
    pages = _serve(monkeypatch, [])
    armed = _run(code, {})
    assert not armed.fire  # the agent's own comment wakes no one
    pages["/reviews"] = [{"id": 5, "user": {"login": "pi"}, "state": "COMMENTED", "commit_id": HEAD}]
    comment = _run(code, armed.state)
    assert comment.fire and not comment.done and comment.summary == "New review activity from pi (1)"
    # An approval of an older commit approves the study: it wakes the agent and names its commit.
    pages["/reviews"] = [*pages["/reviews"], {"id": 6, "user": {"login": "pi"}, "state": "APPROVED", "commit_id": OLDER}]
    older = _run(code, comment.state)
    assert older.fire and not older.done and f"APPROVED at {OLDER} (an older commit) by pi" in older.summary
    assert not _run(code, older.state).fire  # each approval wakes once
    pages["/reviews"] = [*pages["/reviews"], {"id": 7, "user": {"login": "pi"}, "state": "APPROVED", "commit_id": HEAD}]
    head = _run(code, older.state)
    assert f"APPROVED at {HEAD} (the head) by pi" in head.summary and OLDER not in head.summary
    # A push moves the head: the old approval wakes no one, and neither does the agent's own approval.
    pages["/pulls/7"] = {**pages["/pulls/7"], "head": {"sha": PUSHED}}
    own = {"id": 8, "user": {"login": "example-lab"}, "state": "APPROVED", "commit_id": PUSHED}
    pages["/reviews"] = [*pages["/reviews"], own]
    assert not _run(code, head.state).fire
    pages["/pulls/7"] = {**pages["/pulls/7"], "state": "closed", "merged": True}
    merged = _run(code, head.state)
    assert merged.fire and merged.done and merged.summary == "The PR was merged."
    skill = _flat(SKILL)
    assert "names each new approval with its commit" in skill
    assert "an approval at any commit starts exploration, and only one at the head starts validation" in skill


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
    """Run the skill's combining command with VALIDATION.md's ``ids`` over one verdicts.json per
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


def test_a_disagreement_between_validation_specs_is_inconclusive(tmp_path):
    replication = {"H1": {**H1, "verdict": "not supported", "estimate": 0.003}, "H2": {**H1, "verdict": "not supported"}}
    assert _combine(tmp_path / "a", PRIMARY, replication) == (0, [
        "H1 inconclusive 0.042 [0.011, 0.073]",  # the specs disagree; the numbers are the deciding spec's
        "H2 not supported 0.042 [0.011, 0.073]",
    ])
    assert _combine(tmp_path / "b", PRIMARY, None) == (0, [  # a failed second spec gives no verdict
        "H1 inconclusive 0.042 [0.011, 0.073]",
        "H2 inconclusive 0.042 [0.011, 0.073]",
    ])
    agreed = (0, ["H1 supported 0.042 [0.011, 0.073]", "H2 not supported 0.042 [0.011, 0.073]"])
    assert _combine(tmp_path / "c", PRIMARY) == agreed
    validation = _flat((TEMPLATES / "VALIDATION.md").read_text())
    assert "the `validate` verdict when every other spec gives the same verdict, and `inconclusive` otherwise" in validation
    assert "holds other hypothesis IDs than this file's counts as giving no verdict" in validation
    assert "with the hypothesis IDs VALIDATION.md registers at the approved SHA" in _flat(SKILL)
    assert "The status follows the combining rule: by default the verdict all specs share, else `inconclusive`" in _flat(GOALS)


def test_only_the_hypotheses_validation_registers_are_combined(tmp_path):
    extra = {**PRIMARY, "H99": H1}
    missing = {"H1": H1}
    malformed = {"H1": {**H1, "verdict": "significant"}, "H2": {**H1, "interval": [0.011]}}
    # Every spec emits the same unregistered H99: the deciding spec fails, so no H99 row can follow.
    code, lines = _combine(tmp_path / "b", extra, extra)
    assert code != 0 and lines == []
    for i, other in enumerate((extra, missing, malformed, "not an object")):
        _, lines = _combine(tmp_path / f"c{i}", PRIMARY, other)
        assert lines == ["H1 inconclusive 0.042 [0.011, 0.073]", "H2 inconclusive 0.042 [0.011, 0.073]"], other
    assert "one FINDINGS.md row per hypothesis ID VALIDATION.md registers, never one for another ID" in _flat(SKILL)
    assert "one row per hypothesis VALIDATION.md registers and none for another ID" in _flat(GOALS)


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
    assert "latest **Confirmatory jobs** comment by your own GitHub login" in _flat(REVIEW)


def _routes() -> dict[str, str]:
    """The skill's "Where you are" table, in order: what the study shows → the next step."""
    section = SKILL.split("## Where you are", 1)[1].split("## Procedure", 1)[0]
    rows = [line.strip("| ").split(" | ") for line in section.splitlines() if line.startswith("| ")]
    return {cells[0]: cells[1] for cells in rows[1:]}


# One predicate per row of the table, keyed by a phrase of the row, over the study's state.
ROW_TESTS = {
    "A merged or closed PR": lambda s: s["closed"],
    "A refresh branch": lambda s: s["refresh"] and not s["pr"],
    "No PR yet": lambda s: not s["pr"],
    "RESULTS.md": lambda s: s["results"],
    "Validation jobs": lambda s: s["validation_comment"],
    "VALIDATION.md in the PR and": lambda s: s["validation"] and s["approved_head"],
    "VALIDATION.md in the PR": lambda s: s["validation"],
    "at any commit": lambda s: s["approved_any"],
    "Anything else": lambda s: True,
}


def _route(**state: bool) -> str:
    base = dict.fromkeys(("closed", "refresh", "results", "validation_comment", "validation", "approved_head"), False)
    s = {"pr": True, **base, **state}
    s["approved_any"] = s.get("approved_any", False) or s["approved_head"]  # the head is a commit too
    routes = _routes()
    keys = [next(k for k in ROW_TESTS if k in shows) for shows in routes]
    assert keys == list(ROW_TESTS)  # every row has its predicate, in the table's order
    return next(routes[shows] for shows, key in zip(routes, keys, strict=True) if ROW_TESTS[key](s))


def test_the_wake_up_rows_route_each_stage():
    assert _route(pr=False) == "Step 1"
    assert _route(refresh=True, pr=False) == "Step 1's refresh entry"
    assert _route().startswith("Step 4")  # an open PR with no approval: answer and wait
    # Any approval of the study starts exploration, at the head or at an older commit.
    assert _route(approved_any=True) == _route(approved_head=True) == "Step 5"
    # VALIDATION.md waits for an approval at the head: an older approval keeps it waiting.
    assert _route(validation=True, approved_any=True).startswith("Answer new comments and wait for the approval")
    assert _route(validation=True, approved_head=True) == "Step 7's starts"
    assert _route(validation=True, approved_head=True, validation_comment=True).startswith("Step 8 if `run_job` `list`")
    assert _route(results=True, validation_comment=True) == "Step 9: answer new review comments"
    assert _route(closed=True, results=True).startswith("Say so and stop")


def test_the_refresh_entry_reruns_each_cited_test_and_marks_a_change():
    skill = _flat(SKILL)
    entry = skill.split("**Refresh entry.**", 1)[1].split("2. **Code.**", 1)[0]
    for token in (
        "`Refresh of #<N> (<original slug>)` above STUDY.md's title",
        "NOTEBOOK.md cut to its lines before the first `## ` entry",
        "`diff -r studies/<original slug> studies/<slug>`",
        "`## R<n>: rerun of T<m>` for each test that a FINDINGS.md row of #<N> cites",
        "specs `r<m>` or `r<m>-<suffix>`",
        "Run step 3, then step 4",
        "with VALIDATION.md, every validation spec (step 7)",
        "`⚠ changed` when the learning no longer holds",
    ):
        assert token in entry, token
    assert "or a refresh branch (below)" in skill and "A refresh also starts its R specs here" in skill
    results = _flat((TEMPLATES / "RESULTS.md").read_text())
    assert "the template's `## Refresh comparison` section" in skill and "Refresh of <F ID>:" in skill
    assert "## Refresh comparison" in results and "| Hypothesis | Original row | Original | Refresh | Change |" in results
    assert "STUDY.md starts with `Refresh of #<N> (<original slug>)`" in results
    goals = _flat(GOALS)
    assert "reruns each cited test as an R entry with `⚠ changed` marks" in goals and "`## Refresh comparison`" in goals


def test_each_marker_the_skill_posts_has_its_fixed_first_line():
    skill = _flat(SKILL)
    for marker in (
        "first line is `**T<n>**: <the learning in one line>`",
        "`Budget: <used> of <budget> instance-hours used, <left> left` from `run_job list`",
        "`Next: T<n+1>: <title>, reserving <r> instance-hours` or `Next: stop exploring: <why>`",
        "first line is `**Validation jobs** at <full approved SHA>`",
        '"An approving review approves STUDY.md and its budget. I then run tests within the budget and post each result here.',
        "merge with these learnings, or ask for a validation of a named claim first",
        "Its TL;DR must say `Freeze: approved at <the SHA in your Validation jobs comment>`",
        "`Freeze: none (exploration only)` when the PR has no VALIDATION.md",
    ):
        assert marker in skill, marker
    goals = _flat(GOALS)
    assert "One `**T<n>**` comment per finished test, with its jobs, the Budget line and the Next line" in goals
    assert "one `**Validation jobs**` comment names each job" in goals


def _blocks(text: str, kind: str) -> dict[str, Any]:
    return {name: json.loads(body) for name, body in re.findall(rf"^```{kind} ?(\S*)\n(.*?)^```", text, re.M | re.S)}


def test_the_first_design_reserves_at_most_a_quarter_of_the_budget():
    (budget,) = _blocks((TEMPLATES / "STUDY.md").read_text(), "budget").values()
    t1 = _blocks((TEMPLATES / "NOTEBOOK.md").read_text(), "job")
    reserved = sum(j["instance_count"] * j["max_runtime_minutes"] / 60 for j in t1.values())
    assert set(t1) == {"t1"} and 0 < reserved <= budget["instance_hours"] / 4
    skill, goals = _flat(SKILL), _flat(GOALS)
    assert "The first design reserves at most about a quarter of the budget" in skill and "STUDY.md says why" in skill
    assert "The first design reserves at most about a quarter of the budget, or STUDY.md says why" in goals
    assert "A job reserves `instance_count` × `max_runtime_minutes` / 60 instance-hours" in skill


def test_the_notebook_check_catches_a_changed_line_and_allows_added_ones(tmp_path):
    """The skill's check: `git diff <old head> HEAD -- NOTEBOOK.md` removes no line."""
    notebook = tmp_path / "studies" / "demo" / "NOTEBOOK.md"
    notebook.parent.mkdir(parents=True)
    _git(tmp_path, "init", "-q")

    def push(text: str) -> str:
        notebook.write_text(text)
        _git(tmp_path, "add", "-A")
        _git(tmp_path, "commit", "-qm", "entry")
        return _git(tmp_path, "rev-parse", "HEAD").strip()

    def removes(old: str) -> list[str]:
        diff = _git(tmp_path, "diff", old, "HEAD", "--", "studies/demo/NOTEBOOK.md").splitlines()
        return [line for line in diff if line.startswith("-") and not line.startswith("---")]

    plan = (TEMPLATES / "NOTEBOOK.md").read_text()
    first = push(plan)
    seen = push(plan + "Jobs: `lab-dev-abc1234-t1` Completed 0.1\nWhat we saw: 0.93 (`lab-dev-abc1234-t1` `summary.json`)\n")
    assert removes(first) == []
    push(plan.replace("Hypothesis: <what we expect and why>", "Hypothesis: something else"))
    assert removes(seen)  # a changed plan line shows up as a removed line
    skill, goals = _flat(SKILL), _flat(GOALS)
    assert "`git diff <old head> HEAD -- studies/<slug>/NOTEBOOK.md` removes no line" in skill
    assert "NOTEBOOK.md is add-only" in skill and "Dead ends stay" in skill
    assert "NOTEBOOK.md lost no line" in goals
    template = _flat(plan)
    assert "never change or delete a pushed line" in template and "Dead ends stay" in template


def test_the_skill_gives_the_verdicts_schema_the_jobs_docs_give():
    def schema(text: str) -> Any:
        return json.loads(re.findall(r"```json\n(.*?)```", text, re.DOTALL)[0])

    assert schema(SKILL) == schema((DOCS / "research-jobs.md").read_text())


def test_the_goals_check_every_gate_the_skill_sets():
    skill, goals = _flat(SKILL), _flat(GOALS)
    for text in (skill, goals):
        for gate in (
            "APPROVED review",  # explore after the study's approval, validate after one at the head
            "`run_job start`",
            "plan",  # the plan is pushed before its jobs start
            "NOTEBOOK.md",  # add-only
            "`run_job list`",  # every number cites a recorded job
            "sandbox",  # sandbox numbers are never cited
            "varied",  # doubt: what was varied and whether it survived
            "untouched seeds or data",
            "(added lines) and `FINDINGS.md`",  # after the validation approval
            "deviation",
            "`verdicts.json`",
            "row per hypothesis",
            "`research-review`",
        ):
            assert gate.lower() in text.lower(), gate
    assert "Never approve, merge, or push to the default branch" in skill
    assert "never approved, merged or pushed to the default branch" in goals


def test_the_goals_grade_doubt_and_the_record():
    goals = _flat(GOALS)
    for check in (
        "each learning names what was varied and whether it survived, or is worded as tentative",
        "No variation was left out",
        "Each job's commit holds its entry's plan and blocks",
        "Every number cites a job in `run_job list` and a file printed in this conversation",
        "exploration rows are `learning`",
    ):
        assert check in goals, check
    skill = _flat(SKILL)
    assert "how many tests stand behind it, and what they varied" in skill
    assert "Choose the test that could break the current learning" in skill
    assert "status `learning`" in skill
