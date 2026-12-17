"""Research jobs infrastructure: a private evidence bucket, a narrow SageMaker job role, and grants
scoped to this deployment's job names. Synthesized with the switch on and off; no account."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Template

if sys.version_info < (3, 11):
    pytest.skip("the CDK app reads uv.lock with tomllib", allow_module_level=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "infra"))
from stacks import scheduler_stack  # noqa: E402
from stacks.common import Naming  # noqa: E402
from stacks.research_jobs_stack import ResearchJobsStack  # noqa: E402

_ENV = cdk.Environment(account="111111111111", region="us-west-2")
_NAMING = Naming(name="example-agent", env="preview")
_IMAGE = "111111111111.dkr.ecr.us-west-2.amazonaws.com/example-training:2.5-cpu"
_JOBS = "arn:aws:sagemaker:us-west-2:111111111111:training-job/example-agent-preview-*"
_SECRET = "arn:aws:secretsmanager:us-west-2:111111111111:secret:example/config-AbCdEf"
_AGENT_ROLE_ARN = {"Fn::Join": ["", ["arn:", {"Ref": "AWS::Partition"},
                                     ":iam::111111111111:role/example-agent-preview-agent-runtime-exec"]]}


@pytest.fixture(scope="module")
def template() -> Template:
    return Template.from_stack(ResearchJobsStack(cdk.App(), "ResearchJobs", naming=_NAMING, image=_IMAGE, env=_ENV))


def _policy(t: Template, name: str) -> dict[str, Any]:
    (policy,) = t.find_resources("AWS::IAM::Policy", {"Properties": {"PolicyName": name}}).values()
    return policy["Properties"]


def _by_sid(statements: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {s.get("Sid", ""): s for s in statements}


def _bucket_id(t: Template) -> str:
    (bucket_id,) = t.find_resources("AWS::S3::Bucket")
    return bucket_id


def _role_id(t: Template) -> str:
    (role_id,) = t.find_resources("AWS::IAM::Role", {"Properties": {"RoleName": "example-agent-preview-research-job"}})
    return role_id


def test_the_evidence_bucket_is_private_and_kept(template: Template) -> None:
    (bucket,) = template.find_resources("AWS::S3::Bucket").values()
    props = bucket["Properties"]
    assert props["BucketName"] == "example-agent-preview-research-111111111111"
    assert props["PublicAccessBlockConfiguration"] == dict.fromkeys(
        ("BlockPublicAcls", "BlockPublicPolicy", "IgnorePublicAcls", "RestrictPublicBuckets"), True
    )
    assert props["BucketEncryption"]["ServerSideEncryptionConfiguration"] == [
        {"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}
    ]
    assert props["VersioningConfiguration"] == {"Status": "Enabled"}
    assert props["OwnershipControls"] == {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]}
    assert bucket["DeletionPolicy"] == "Retain" and "AccessControl" not in props


def test_the_bucket_policy_denies_plain_http_and_foreign_result_and_ledger_writes(template: Template) -> None:
    (policy,) = template.find_resources("AWS::S3::BucketPolicy").values()
    statements = policy["Properties"]["PolicyDocument"]["Statement"]
    # Every "*" principal is a Deny: nothing here grants public access. Only the deletion deny has no condition.
    assert all(s["Effect"] == "Deny" and (s.get("Condition") or s["Sid"] == "EvidenceIsNeverDeleted") for s in statements)
    tls = next(s for s in statements if "aws:SecureTransport" in json.dumps(s.get("Condition")))
    assert tls["Condition"] == {"Bool": {"aws:SecureTransport": "false"}} and tls["Action"] == "s3:*"
    results = _by_sid(statements)["ResultsOnlyFromTheJobRole"]
    assert results["Action"] == "s3:PutObject" and results["Principal"] == {"AWS": "*"}
    assert results["Condition"] == {"ArnNotEquals": {"aws:PrincipalArn": {"Fn::GetAtt": [_role_id(template), "Arn"]}}}
    assert json.dumps(results["Resource"]).endswith('"/jobs/*"]]}')
    # The job ledger: only the agent runtime role writes an entry.
    ledger = _by_sid(statements)["LedgerOnlyFromTheAgent"]
    assert ledger["Action"] == "s3:PutObject" and ledger["Principal"] == {"AWS": "*"}
    assert ledger["Condition"] == {"ArnNotEquals": {"aws:PrincipalArn": _AGENT_ROLE_ARN}}
    assert json.dumps(ledger["Resource"]).endswith('"/ledger/*"]]}')
    # No principal deletes evidence or one of its versions, the agent runtime role included.
    never = _by_sid(statements)["EvidenceIsNeverDeleted"]
    assert never["Action"] == ["s3:DeleteObject", "s3:DeleteObjectVersion"] and never["Principal"] == {"AWS": "*"}
    assert "Condition" not in never
    assert [json.dumps(r).rsplit('"', 2)[-2] for r in never["Resource"]] == ["/code/*", "/jobs/*", "/ledger/*"]


def test_the_job_role_reads_code_writes_results_logs_and_pulls_one_image(template: Template) -> None:
    role_id = _role_id(template)
    trust = template.find_resources("AWS::IAM::Role")[role_id]["Properties"]["AssumeRolePolicyDocument"]
    assert trust["Statement"] == [{
        "Action": "sts:AssumeRole", "Effect": "Allow", "Principal": {"Service": "sagemaker.amazonaws.com"},
        "Condition": {
            "StringEquals": {"aws:SourceAccount": "111111111111"},
            # Only this deployment's training jobs: another job in the account can't assume it.
            "ArnLike": {"aws:SourceArn": _JOBS},
        },
    }]
    (policy,) = [p["Properties"] for p in template.find_resources("AWS::IAM::Policy").values()
                 if p["Properties"]["Roles"] == [{"Ref": role_id}]]
    s = _by_sid(policy["PolicyDocument"]["Statement"])
    assert set(s) == {"ReadCode", "WriteResults", "LogGroup", "LogStreams", "RegistryToken", "PullTrainingImage"}
    assert (s["ReadCode"]["Action"], s["WriteResults"]["Action"]) == ("s3:GetObject", "s3:PutObject")
    assert json.dumps(s["ReadCode"]["Resource"]).endswith('"/code/*"]]}')
    assert json.dumps(s["WriteResults"]["Resource"]).endswith('"/jobs/*"]]}')
    logs = "arn:aws:logs:us-west-2:111111111111:log-group:/aws/sagemaker/TrainingJobs"
    assert s["LogStreams"]["Resource"] == f"{logs}:log-stream:example-agent-preview-*"
    assert s["LogGroup"]["Resource"] == [logs, f"{logs}:*"]
    assert s["PullTrainingImage"]["Resource"] == "arn:aws:ecr:us-west-2:111111111111:repository/example-training"
    assert (s["RegistryToken"]["Action"], s["RegistryToken"]["Resource"]) == ("ecr:GetAuthorizationToken", "*")


def test_the_agent_may_create_only_tagged_jobs_of_this_deployment_and_pass_only_the_job_role(template: Template) -> None:
    policy = _policy(template, "example-agent-preview-research-jobs-agent")
    assert policy["Roles"] == ["example-agent-preview-agent-runtime-exec"]
    s = _by_sid(policy["PolicyDocument"]["Statement"])
    keys = ["ManagedBy", "repo", "pr", "sha", "study", "spec", "phase", "approver", "approval"]
    assert s["CreateResearchJobs"]["Condition"] == {
        "StringEquals": {"aws:RequestTag/ManagedBy": "example-agent-preview"},
        "ForAllValues:StringEquals": {"aws:TagKeys": keys},
    }
    assert s["TagResearchJobsOnCreate"]["Condition"]["StringEquals"] == {
        "aws:RequestTag/ManagedBy": "example-agent-preview", "sagemaker:TaggingAction": "CreateTrainingJob",
    }
    assert s["OperateResearchJobs"]["Action"] == ["sagemaker:DescribeTrainingJob", "sagemaker:StopTrainingJob"]
    for sid in ("CreateResearchJobs", "TagResearchJobsOnCreate", "OperateResearchJobs"):
        assert s[sid]["Resource"] == _JOBS
    assert s["PassResearchJobRole"] == {
        "Sid": "PassResearchJobRole", "Action": "iam:PassRole", "Effect": "Allow",
        "Resource": {"Fn::GetAtt": [_role_id(template), "Arn"]},
        "Condition": {"StringEquals": {"iam:PassedToService": "sagemaker.amazonaws.com"}},
    }
    assert s["WriteResearchCode"]["Action"] == "s3:PutObject"
    assert json.dumps(s["WriteResearchCode"]["Resource"]).endswith('"/code/*"]]}')
    # The job ledger: read and write its entries, and list only under ledger/.
    assert s["RecordResearchJobs"]["Action"] == ["s3:GetObject", "s3:PutObject"]
    assert json.dumps(s["RecordResearchJobs"]["Resource"]).endswith('"/ledger/*"]]}')
    assert s["ListResearchJobs"]["Action"] == "s3:ListBucket"
    assert s["ListResearchJobs"]["Condition"] == {"StringLike": {"s3:prefix": "ledger/*"}}
    assert s["ListResearchJobs"]["Resource"] == {"Fn::GetAtt": [_bucket_id(template), "Arn"]}
    assert set(s) == {
        "CreateResearchJobs", "TagResearchJobsOnCreate", "OperateResearchJobs", "PassResearchJobRole",
        "WriteResearchCode", "RecordResearchJobs", "ListResearchJobs",
    }


def test_the_sandbox_reads_evidence_and_writes_none(template: Template) -> None:
    policy = _policy(template, "example-agent-preview-research-jobs-sandbox")
    assert policy["Roles"] == ["example-agent-preview-sandbox-runtime-exec"]
    actions = {a for st in policy["PolicyDocument"]["Statement"] for a in [st["Action"]]}
    assert actions == {"s3:GetObject", "s3:ListBucket"}
    # The record reaches the model only through run_job list: no ledger read here or for the job role.
    assert "/ledger/" not in json.dumps(policy)
    (job_policy,) = [p for p in template.find_resources("AWS::IAM::Policy").values()
                     if p["Properties"]["Roles"] == [{"Ref": _role_id(template)}]]
    assert "/ledger/" not in json.dumps(job_policy)


def test_no_sagemaker_grant_has_a_wildcard_resource(template: Template) -> None:
    for policy in template.find_resources("AWS::IAM::Policy").values():
        for st in policy["Properties"]["PolicyDocument"]["Statement"]:
            actions = st["Action"] if isinstance(st["Action"], list) else [st["Action"]]
            if any(a.startswith("sagemaker:") for a in actions):
                assert st["Resource"] == _JOBS


@pytest.mark.parametrize("image", ["", "pytorch-training:latest", "docker.io/library/python:3.12", f"{_IMAGE} "])
def test_the_stack_needs_an_ecr_image(image: str) -> None:
    with pytest.raises(ValueError, match="research_jobs_image"):
        ResearchJobsStack(cdk.App(), "ResearchJobs", naming=_NAMING, image=image, env=_ENV)


def _check_runner(tmp_path_factory: pytest.TempPathFactory, research_jobs: bool) -> tuple[dict[str, Any], list[Any]]:
    asset, layer = tmp_path_factory.mktemp("poller"), tmp_path_factory.mktemp("monty-layer")
    (layer / "bin").mkdir()
    (layer / "bin" / "monty").write_text("")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(scheduler_stack, "monty_layer_dir", lambda: (layer, "0" * 64))
        stack = scheduler_stack.SchedulerStack(
            cdk.App(), "Scheduler", naming=_NAMING, secret_arn=_SECRET, poller_asset=str(asset), env=_ENV,
            runtime_arn="arn:aws:bedrock-agentcore:us-west-2:111111111111:runtime/agent-1", research_jobs=research_jobs,
        )
    t = Template.from_stack(stack)
    ((_, fn),) = t.find_resources(
        "AWS::Lambda::Function", {"Properties": {"FunctionName": "example-agent-preview-check-runner"}}
    ).items()
    role_ref = {"Ref": fn["Properties"]["Role"]["Fn::GetAtt"][0]}
    statements = [st for p in t.find_resources("AWS::IAM::Policy").values() if role_ref in p["Properties"]["Roles"]
                  for st in p["Properties"]["PolicyDocument"]["Statement"]]
    return fn["Properties"]["Environment"]["Variables"], statements


def test_the_check_runner_describes_jobs_only_with_the_switch(tmp_path_factory: pytest.TempPathFactory) -> None:
    env, statements = _check_runner(tmp_path_factory, research_jobs=True)
    assert env["STRANDLY_JOB_PREFIX"] == "example-agent-preview-"
    assert {"Action": "sagemaker:DescribeTrainingJob", "Effect": "Allow", "Resource": _JOBS} in statements
    env, statements = _check_runner(tmp_path_factory, research_jobs=False)
    assert "STRANDLY_JOB_PREFIX" not in env and "sagemaker" not in json.dumps(statements)


def _synth(tmp_path: Path, **context: str) -> list[str]:
    app = Path(__file__).resolve().parents[2] / "infra" / "app.py"
    context = {"name": "example-agent", "env": "preview", "account": "111111111111", "region": "us-west-2",
               "secret_arn": _SECRET, **context}
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "STRANDLY_"))}
    environment.update({"AWS_CONFIG_FILE": os.devnull, "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
                        "AWS_EC2_METADATA_DISABLED": "true", "CDK_OUTDIR": str(tmp_path),
                        "CDK_CONTEXT_JSON": json.dumps(context)})
    subprocess.run([sys.executable, str(app)], cwd=app.parent, env=environment, check=True)
    return sorted(p.name for p in tmp_path.glob("*ResearchJobs*.template.json"))


def test_the_app_creates_the_stack_only_with_the_switch(tmp_path: Path) -> None:
    assert _synth(tmp_path / "on", research_jobs="true", research_jobs_image=_IMAGE) == [
        "Example-agent-ResearchJobs-preview.template.json"
    ]
    assert _synth(tmp_path / "off") == []
