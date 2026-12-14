"""The study skill: its check jobs run in real Monty, its tool calls name the real tools'
parameters, its goals hold its gates, and the critic never gets ``run_job``."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from strandly import research
from strandly.core.context import RuntimeContext
from strandly.ops.watches.host import Host
from strandly.ops.watches.runner import CheckResult, run_check
from strandly.plugins.goal import CRITIC_EXCLUDED_TOOLS
from strandly.tools.run_job import RUN_JOB_TOOL_NAME, make_run_job
from strandly.tools.schedule import SCHEDULE_TOOL_NAME, make_schedule_tool

STUDY = research.skills() / "study"
SKILL = (STUDY / "SKILL.md").read_text()
GOALS = (STUDY / "GOALS.md").read_text()
REVIEW_CHECK, JOBS_CHECK = re.findall(r"```python\n(.*?)```", SKILL, re.DOTALL)
DOCS = Path(__file__).resolve().parents[3] / "docs"
JOBS = ["lab-dev-abc1234-primary", "lab-dev-abc1234-replication"]
HEAD, PUSHED = "a" * 40, "b" * 40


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


def test_the_review_check_wakes_on_others_activity_and_names_an_approval_at_the_head(monkeypatch):
    code = REVIEW_CHECK.replace("OWNER/REPO", "example-org/lab-program").replace("NUMBER", "7")
    code = code.replace("YOUR_LOGIN", "example-lab")
    pages: dict[str, Any] = {
        "/pulls/7": {"state": "open", "merged": False, "draft": False, "head": {"sha": HEAD}},
        "/check-runs": {"check_runs": []},
        "/status": {"statuses": []},
        "/reviews": [],
        "/issues/7/comments": [{"id": 1, "user": {"login": "example-lab"}}],
        "/pulls/7/comments": [],
    }
    monkeypatch.setattr(
        Host, "_github_sync", lambda self, url: next(v for k, v in pages.items() if url.split("?")[0].endswith(k))
    )

    def run(state: dict[str, Any]) -> CheckResult:
        result = asyncio.run(run_check(code, state, Host(github_token=None, managed_owners=["example-org"])))
        assert result.error is None
        return result

    armed = run({})
    assert not armed.fire  # the agent's own comment wakes no one
    pages["/reviews"] = [{"id": 5, "user": {"login": "pi"}, "state": "COMMENTED", "commit_id": HEAD}]
    comment = run(armed.state)
    assert comment.fire and not comment.done and comment.summary == "New review activity from pi (1)"
    pages["/reviews"] = [*pages["/reviews"], {"id": 6, "user": {"login": "pi"}, "state": "APPROVED", "commit_id": HEAD}]
    approved = run(comment.state)
    assert approved.fire and not approved.done and f"APPROVED at head {HEAD} by pi" in approved.summary
    assert not run(approved.state).fire
    # A push moves the head: the old approval names nothing, and the agent's own review wakes no one.
    pages["/pulls/7"] = {**pages["/pulls/7"], "head": {"sha": PUSHED}}
    own = {"id": 7, "user": {"login": "example-lab"}, "state": "COMMENTED", "commit_id": PUSHED}
    pages["/reviews"] = [*pages["/reviews"], own]
    assert not run(approved.state).fire
    pages["/pulls/7"] = {**pages["/pulls/7"], "state": "closed", "merged": True}
    merged = run(approved.state)
    assert merged.fire and merged.done and merged.summary == "The PR was merged."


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


def test_the_skill_gives_the_verdicts_schema_the_jobs_docs_give():
    def schema(text: str) -> Any:
        return json.loads(re.findall(r"```json\n(.*?)```", text, re.DOTALL)[0])

    assert schema(SKILL) == schema((DOCS / "research-jobs.md").read_text())


def test_the_goals_check_every_gate_the_skill_sets():
    skill, goals = " ".join(SKILL.split()), " ".join(GOALS.split())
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
