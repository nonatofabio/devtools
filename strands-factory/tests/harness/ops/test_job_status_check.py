"""``job_status``: a check reads only this deployment's training jobs, and only where research jobs
are on. The check from docs/research-jobs.md runs in real Monty against a fake SageMaker client."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from strandly.core.config import Config
from strandly.ops.lambdas.check_runner import handler
from strandly.ops.watches import host as host_module
from strandly.ops.watches.host import MAX_REQUESTS, Host
from strandly.ops.watches.runner import run_check
from strandly.tools.toolset import _check_host

NAME = "lab-dev-abc1234-primary"
END = datetime(2026, 12, 14, 9, 30, tzinfo=timezone.utc)


class FakeSageMaker:
    def __init__(self, status: str = "InProgress", reason: str | None = None) -> None:
        self.job = {"TrainingJobStatus": status, "SecondaryStatus": "Training"}
        if reason:
            self.job.update(FailureReason=reason, TrainingEndTime=END)  # type: ignore[arg-type]
        self.names: list[str] = []

    def describe_training_job(self, TrainingJobName: str) -> dict[str, Any]:  # noqa: N803 - boto3's name
        self.names.append(TrainingJobName)
        return {"TrainingJobName": TrainingJobName, **self.job}


def _host(fake: FakeSageMaker, prefix: str | None = "lab-dev-") -> Host:
    return Host(github_token=None, managed_owners=[], job_prefix=prefix, sagemaker=lambda: fake)


def test_job_status_is_compact() -> None:
    fake = FakeSageMaker("Failed", "AlgorithmError: run.py exited with 3")
    host = _host(fake)
    assert asyncio.run(host.job_status(NAME)) == {
        "name": NAME, "status": "Failed", "secondary_status": "Training",
        "failure_reason": "AlgorithmError: run.py exited with 3", "end_time": END.isoformat(),
    }
    assert fake.names == [NAME] and host.requests == 1


@pytest.mark.parametrize(
    "name", ["other-dev-abc1234-primary", "lab-devx-abc1234-primary", "lab-dev", "lab-dev-", "lab-dev-a_b", 7, None]
)
def test_job_status_refuses_other_jobs(name: Any) -> None:
    fake = FakeSageMaker()
    host = _host(fake)
    with pytest.raises(PermissionError, match="lab-dev-"):
        asyncio.run(host.job_status(name))
    assert fake.names == [] and host.requests == 0


def test_job_status_exists_only_with_a_job_prefix() -> None:
    fake = FakeSageMaker()
    assert "job_status" in _host(fake).functions()
    host = _host(fake, prefix=None)
    assert "job_status" not in host.functions()
    with pytest.raises(PermissionError):
        asyncio.run(host.job_status(NAME))
    assert fake.names == []


def test_job_status_counts_against_the_request_budget() -> None:
    host = _host(FakeSageMaker())
    host.requests = MAX_REQUESTS
    with pytest.raises(RuntimeError, match="at most"):
        asyncio.run(host.job_status(NAME))


def _doc_check() -> str:
    text = (Path(__file__).resolve().parents[3] / "docs" / "research-jobs.md").read_text()
    return text.split("```python\n", 1)[1].split("```", 1)[0].replace("JOB_NAME", NAME)


def test_the_documented_check_waits_then_fires_once_when_the_job_ends() -> None:
    running = asyncio.run(run_check(_doc_check(), {}, _host(FakeSageMaker())))
    assert running.error is None and not running.fire and not running.done
    ended = asyncio.run(run_check(_doc_check(), {}, _host(FakeSageMaker("Failed", "out of memory"))))
    assert ended.error is None and ended.fire and ended.done
    assert ended.summary == f"{NAME} ended Failed: out of memory"


def test_the_check_runner_gets_job_status_only_from_its_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(host_module, "_sagemaker_client", lambda: FakeSageMaker("Completed"))
    event = {"code": _doc_check(), "state": {}, "managed_owners": []}
    monkeypatch.delenv("STRANDLY_JOB_PREFIX", raising=False)
    assert handler.lambda_handler(dict(event))["error"]
    monkeypatch.setenv("STRANDLY_JOB_PREFIX", "lab-dev-")
    result = handler.lambda_handler(dict(event))
    assert not result.get("error") and result["fire"] and result["summary"] == f"{NAME} ended Completed"


def test_the_arming_run_gets_job_status_with_the_job_configuration() -> None:
    values = {
        "STRANDLY_JOB_ROLE_ARN": "arn:aws:iam::111111111111:role/lab-dev-research-job",
        "STRANDLY_JOB_BUCKET": "lab-dev-research-111111111111",
        "STRANDLY_JOB_IMAGE": "111111111111.dkr.ecr.us-west-2.amazonaws.com/example-training:1",
        "STRANDLY_TEST_MANAGED_BY_VALUE": "lab-dev",
    }
    assert "job_status" in _check_host(Config(values=values)).functions()
    assert "job_status" not in _check_host(Config(values={**values, "STRANDLY_JOB_BUCKET": ""})).functions()
