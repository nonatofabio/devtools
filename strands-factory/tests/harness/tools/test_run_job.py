"""``run_job``: a maintainer's approval at the head commit starts the preregistered job, nothing else.

GitHub is a fake answering REST paths; S3 records the upload; SageMaker is a real botocore client
under ``Stubber``, so the CreateTrainingJob request is checked against the service model.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import urllib.error
from datetime import datetime, timezone
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

from strandly.core.config import Config
from strandly.core.context import RuntimeContext
from strandly.tools import run_job as rj
from strandly.tools.toolset import build_tools

SHA = "abc1234" + "0" * 33
OTHER_SHA = "def5678" + "0" * 33
REPO = "example-org/program"
PR_URL = f"https://github.com/{REPO}/pull/7"
NAME = f"lab-dev-{SHA[:7]}-primary"
VALUES = {
    "STRANDLY_GITHUB_TOKEN": "ghp_test",
    "STRANDLY_ALLOWED_OWNERS": "example-org",
    "STRANDLY_JOB_ROLE_ARN": "arn:aws:iam::111111111111:role/lab-dev-research-job",
    "STRANDLY_JOB_BUCKET": "lab-dev-evidence-111111111111",
    "STRANDLY_JOB_IMAGE": "111111111111.dkr.ecr.us-west-2.amazonaws.com/example-training:1",
    "STRANDLY_TEST_MANAGED_BY_VALUE": "lab-dev",
}
SPEC = {
    "entrypoint": "run.py",
    "analysis": "analyze.py",
    "args": {"seed": 1, "fast": True, "label": "a b"},
    "instance_type": "ml.m5.xlarge",
    "instance_count": 1,
    "max_runtime_minutes": 60,
}


def _prereg(spec: dict[str, Any] | str = SPEC, name: str = "primary") -> bytes:
    body = spec if isinstance(spec, str) else json.dumps(spec)
    return f"# Study\n\nText.\n\n```job {name}\n{body}\n```\n".encode()


def _study(**overrides: bytes | None) -> dict[str, bytes | None]:
    files: dict[str, bytes | None] = {
        "studies/s1/PREREG.md": _prereg(),
        "studies/s1/run.py": b"print('run')\n",
        "studies/s1/analyze.py": b"print('analyze')\n",
        "studies/other/secret.py": b"x = 1\n",
        "README.md": b"# program\n",
    }
    files.update(overrides)
    return files


def _tarball(files: dict[str, bytes | None], *, link: str = "", member: str = "") -> bytes:
    """A GitHub-style repository tarball: one top directory and a global pax header."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT, pax_headers={"comment": SHA}) as tar:
        top = tarfile.TarInfo("example-org-program-abc1234")
        top.type = tarfile.DIRTYPE
        tar.addfile(top)
        for path, data in files.items():
            if data is None:
                continue
            info = tarfile.TarInfo(f"example-org-program-abc1234/{path}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        if link:
            info = tarfile.TarInfo(f"example-org-program-abc1234/{link}")
            info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tar.addfile(info)
        if member:
            tar.addfile(tarfile.TarInfo(member), io.BytesIO(b""))
    return buf.getvalue()


def _review(login: str, state: str = "APPROVED", sha: str = SHA) -> dict[str, Any]:
    return {"user": {"login": login}, "state": state, "commit_id": sha}


class FakeGitHub:
    def __init__(self) -> None:
        self.pr: dict[str, Any] = {
            "number": 7, "state": "open", "head": {"sha": SHA}, "base": {"repo": {"full_name": REPO}},
        }
        self.reviews = [_review("pi-maint")]
        self.roles = {"pi-maint": "maintain", "owner": "admin", "writer": "write", "lab-bot": "admin"}
        self.archive = _tarball(_study())
        self.paths: list[str] = []
        # Runs after the archive download: GitHub changing between the tool's two reads.
        self.after_download: Any = lambda g: None
        # Runs while GitHub answers the n-th review-list request (counting from 1).
        self.during_review_read: Any = lambda g, n: None
        self.review_reads = 0

    def rest(self, method: str, path: str, token: str, **_: Any) -> Any:
        assert method == "GET" and token == "ghp_test"
        self.paths.append(path)
        if path == f"/repos/{REPO}/pulls/7":
            return self.pr
        if path.startswith(f"/repos/{REPO}/pulls/7/reviews?"):
            self.review_reads += 1
            reviews = list(self.reviews)
            self.during_review_read(self, self.review_reads)
            return reviews
        login = path.removeprefix(f"/repos/{REPO}/collaborators/").removesuffix("/permission")
        if login in self.roles:
            return {"permission": "write", "role_name": self.roles[login]}
        raise urllib.error.HTTPError(path, 404, "Not Found", None, None)  # type: ignore[arg-type]

    def download(self, path: str, token: str) -> bytes:
        assert path == f"/repos/{REPO}/tarball/{SHA}" and token == "ghp_test"
        self.after_download(self)
        return self.archive


class FakeS3:
    def __init__(self) -> None:
        self.puts: list[dict[str, Any]] = []

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.puts.append(kwargs)
        return {}


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(rj, "_rest_call", fake.rest)
    monkeypatch.setattr(rj, "_download", fake.download)
    monkeypatch.setattr(rj, "resolve_self_login", lambda token: "lab-bot")
    return fake


@pytest.fixture
def aws() -> tuple[FakeS3, Any, Stubber]:
    sagemaker = boto3.client(
        "sagemaker", region_name="us-west-2", aws_access_key_id="testing", aws_secret_access_key="testing"
    )
    with Stubber(sagemaker) as stub:
        yield FakeS3(), sagemaker, stub
        stub.assert_no_pending_responses()


def _tool(aws: tuple[FakeS3, Any, Stubber], values: dict[str, str] = VALUES) -> Any:
    config = Config(values=dict(values))
    settings = rj.job_settings(config)
    assert settings is not None
    s3, sagemaker, _ = aws
    return rj.make_run_job(config.github, settings, {"s3": s3, "sagemaker": sagemaker}.__getitem__)


def _start(aws: Any, **kw: str) -> tuple[str, str]:
    args = {"pr_url": PR_URL, "study": "studies/s1", "spec": "primary", **kw}
    out = _tool(aws)(action="start", **args)
    return out["status"], out["content"][0]["text"]


def _expected_request() -> dict[str, Any]:
    code = f"s3://lab-dev-evidence-111111111111/code/{NAME}/sourcedir.tar.gz"
    return {
        "TrainingJobName": NAME,
        "AlgorithmSpecification": {"TrainingImage": VALUES["STRANDLY_JOB_IMAGE"], "TrainingInputMode": "File"},
        "RoleArn": VALUES["STRANDLY_JOB_ROLE_ARN"],
        "HyperParameters": {
            "sagemaker_program": '"strandly_job.py"',
            "sagemaker_submit_directory": json.dumps(code),
            "sagemaker_container_log_level": "20",
            "sagemaker_job_name": json.dumps(NAME),
            "sagemaker_region": '"us-west-2"',
        },
        "OutputDataConfig": {"S3OutputPath": "s3://lab-dev-evidence-111111111111/jobs/"},
        "ResourceConfig": {"InstanceType": "ml.m5.xlarge", "InstanceCount": 1, "VolumeSizeInGB": 30},
        "StoppingCondition": {"MaxRuntimeInSeconds": 3600},
        "Tags": [
            {"Key": "ManagedBy", "Value": "lab-dev"},
            {"Key": "repo", "Value": REPO},
            {"Key": "pr", "Value": "7"},
            {"Key": "sha", "Value": SHA},
            {"Key": "study", "Value": "studies/s1"},
            {"Key": "spec", "Value": "primary"},
            {"Key": "approver", "Value": "pi-maint"},
        ],
    }


def _members(archive: bytes) -> dict[str, bytes]:
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        return {m.name: tar.extractfile(m).read() for m in tar if m.isfile()}  # type: ignore[union-attr]


def test_maintainer_approval_at_head_starts_the_job(github: FakeGitHub, aws: Any) -> None:
    s3, _, stub = aws
    stub.add_response("create_training_job", {"TrainingJobArn": "arn:x"}, _expected_request())
    status, text = _start(aws)
    assert status == "success", text
    out = json.loads(text)
    assert out["job"] == NAME and out["sha"] == SHA and out["approver"] == "pi-maint"
    assert out["instance"] == "1 x ml.m5.xlarge" and out["max_runtime_minutes"] == 60
    assert out["output"] == f"s3://lab-dev-evidence-111111111111/jobs/{NAME}/output/model.tar.gz"
    assert "check job" in out["next"]
    [put] = s3.puts
    assert put["Bucket"] == "lab-dev-evidence-111111111111"
    assert put["Key"] == f"code/{NAME}/sourcedir.tar.gz"
    # Only the study directory ships, flattened, plus the launcher; the archive is reproducible.
    assert set(_members(put["Body"])) == {"PREREG.md", "run.py", "analyze.py", "strandly_job.py"}
    assert put["Body"][4:8] == b"\0\0\0\0"  # gzip header mtime
    # The PR and the approver's role are read twice: at the start and right before the upload.
    pr, permission = f"/repos/{REPO}/pulls/7", f"/repos/{REPO}/collaborators/pi-maint/permission"
    assert (github.paths.count(pr), github.paths.count(permission)) == (2, 2)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda g: g.pr.update(head={"sha": OTHER_SHA}), "changed while the job was prepared"),
        (lambda g: g.pr.update(state="closed"), "only an open study PR"),
        (lambda g: g.pr.update(base={"repo": {"full_name": "example-org/other"}}), "changed while"),
        (lambda g: g.pr.update(number=8), "changed while"),
        (lambda g: setattr(g, "reviews", [_review("pi-maint", "DISMISSED")]), "No repository admin"),
        (lambda g: setattr(g, "reviews", [_review("owner")]), "No repository admin"),
        (lambda g: g.roles.update({"pi-maint": "write"}), "No repository admin"),
        (lambda g: g.reviews.append(_review("owner", "CHANGES_REQUESTED")), "Maintainer owner requested changes"),
    ],
)
def test_a_change_on_github_before_the_upload_starts_nothing(
    github: FakeGitHub, aws: Any, change: Any, message: str
) -> None:
    github.after_download = change
    status, text = _start(aws)
    assert status == "error" and message in text, text
    assert aws[0].puts == []  # and no CreateTrainingJob: the stubber has no response queued


def test_race_a_push_during_the_second_review_read_starts_nothing(
    github: FakeGitHub, aws: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round-2 review: the head moves while GitHub answers the final review-list request. The
    old approval still matches the old SHA, so only reading the PR last catches the push."""
    creates: list[Any] = []
    monkeypatch.setattr(aws[1], "create_training_job", lambda **kw: creates.append(kw))

    def push(g: FakeGitHub, n: int) -> None:
        if n == 2:
            g.pr.update(head={"sha": OTHER_SHA})

    github.during_review_read = push
    status, text = _start(aws)
    assert status == "error" and "changed while the job was prepared" in text, text
    assert github.review_reads == 2 and github.paths[-1] == f"/repos/{REPO}/pulls/7"
    assert aws[0].puts == [] and creates == []  # zero S3 puts, zero CreateTrainingJob calls


def test_launcher_runs_the_analysis_only_after_the_entrypoint_succeeds(tmp_path: Any) -> None:
    files = {
        "run.py": b"import sys, pathlib\npathlib.Path('ran').write_text(' '.join(sys.argv[1:]))\n",
        "analyze.py": b"import pathlib\npathlib.Path('analyzed').write_text('ok')\n",
    }
    with tarfile.open(fileobj=io.BytesIO(rj._source_archive(files, SPEC)), mode="r:gz") as tar:
        tar.extractall(tmp_path, filter="data")
    done = subprocess.run([sys.executable, "strandly_job.py"], cwd=tmp_path, check=False)
    assert done.returncode == 0
    assert (tmp_path / "ran").read_text() == "--fast true --label a b --seed 1"
    assert (tmp_path / "analyzed").read_text() == "ok"

    (tmp_path / "analyzed").unlink()
    (tmp_path / "run.py").write_text("raise SystemExit(3)\n")
    failed = subprocess.run([sys.executable, "strandly_job.py"], cwd=tmp_path, capture_output=True, check=False)
    assert failed.returncode != 0 and b"run.py exited with 3" in failed.stderr
    assert not (tmp_path / "analyzed").exists()


def _spec(**change: Any) -> bytes:
    return _prereg({**SPEC, **change})


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        (lambda g: setattr(g, "reviews", []), "No repository admin or maintainer"),
        (lambda g: setattr(g, "reviews", [_review("pi-maint", sha=OTHER_SHA)]), "No repository admin"),
        (lambda g: setattr(g, "reviews", [_review("writer")]), "No repository admin"),
        (lambda g: setattr(g, "reviews", [_review("lab-bot")]), "No repository admin"),
        (lambda g: setattr(g, "reviews", [_review("stranger")]), "No repository admin"),
        (lambda g: setattr(g, "reviews", [_review("pi-maint", "DISMISSED")]), "No repository admin"),
        (
            lambda g: setattr(g, "reviews", [_review("pi-maint"), _review("owner", "CHANGES_REQUESTED", OTHER_SHA)]),
            "Maintainer owner requested changes",
        ),
        (
            lambda g: setattr(g, "reviews", [_review("pi-maint"), _review("pi-maint", "CHANGES_REQUESTED")]),
            "Maintainer pi-maint requested changes",
        ),
        (lambda g: g.pr.update(state="closed"), "only an open study PR"),
        (lambda g: g.pr.update(base={"repo": {"full_name": "other-org/program"}}), "not a repository"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/PREREG.md": None}))), "no PREREG.md"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/PREREG.md": _prereg(name="other")}))),
         "exactly one ```job primary"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/run.py": None}))), "does not exist"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/PREREG.md": _spec(entrypoint="../run.py")}))),
         "relative .py path"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/PREREG.md": _spec(entrypoint="/run.py")}))),
         "relative .py path"),
        (lambda g: setattr(g, "archive", _tarball(_study(), link="studies/s1/data.csv")), "link or special file"),
        (lambda g: setattr(g, "archive", _tarball(_study(), member="../escape.py")), "unsafe path"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/strandly_job.py": b""}))), "clashes"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/strandly_job.py/x.txt": b"x"}))),
         "clashes"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/PREREG.md": _spec(instance_type="ml.p5.48xlarge")}))),
         "is not allowed"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/PREREG.md": _spec(instance_count=2)}))),
         "instance_count must be"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/PREREG.md": _spec(max_runtime_minutes=1441)}))),
         "max_runtime_minutes must be"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/PREREG.md": _spec(instance_count=True)}))),
         "instance_count must be"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/PREREG.md": _spec(args={"a": [1]})}))),
         "args must be"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/PREREG.md": _spec(image="x")}))),
         "nothing else"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/PREREG.md": _prereg('{"seed": NaN}')}))),
         "not strict JSON"),
    ],
)
def test_start_is_refused(github: FakeGitHub, aws: Any, setup: Any, message: str) -> None:
    setup(github)
    status, text = _start(aws)
    assert status == "error" and message in text
    assert aws[0].puts == []


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"pr_url": "https://github.com/other-org/program/pull/7"}, "not a repository"),
        ({"pr_url": "https://example.com/example-org/program/pull/7"}, "pr_url must look like"),
        ({"study": "../studies/s1"}, "study must be"),
        ({"study": "/studies/s1"}, "study must be"),
        ({"study": "studies/" + "x" * 249}, "at most 256 characters"),
        ({"spec": "Primary!"}, "spec must be"),
    ],
)
def test_bad_arguments_are_refused_before_github_is_read(
    github: FakeGitHub, aws: Any, args: dict[str, str], message: str
) -> None:
    status, text = _start(aws, **args)
    assert status == "error" and message in text
    assert github.paths == [] and aws[0].puts == []


def test_a_256_character_study_makes_a_valid_request(github: FakeGitHub, aws: Any) -> None:
    study = "studies/" + "x" * 248
    github.archive = _tarball({f"{study}/{k.rsplit('/', 1)[1]}": v for k, v in _study().items() if "/s1/" in k})
    # Botocore checks the request against the service model, the 256-character tag value included.
    aws[2].add_response("create_training_job", {"TrainingJobArn": "arn:x"})
    status, text = _start(aws, study=study)
    assert status == "success", text
    assert aws[0].puts[0]["Key"] == f"code/{NAME}/sourcedir.tar.gz"


def _entries(archive: bytes) -> tuple[int, int]:
    """(entries, unpacked bytes up to the end of the last entry) of an archive."""
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        members = tar.getmembers()
        return len(members), tar.offset


def test_the_entry_cap_counts_every_archive_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _tarball(_study())
    count, _ = _entries(archive)
    monkeypatch.setattr(rj, "_MAX_MEMBERS", count)
    assert set(rj._study_files(archive, "studies/s1")) == {"PREREG.md", "run.py", "analyze.py"}
    monkeypatch.setattr(rj, "_MAX_MEMBERS", count - 1)
    with pytest.raises(rj.JobRefused, match=f"more than {count - 1} entries"):
        rj._study_files(archive, "studies/s1")


def test_a_bomb_of_empty_files_is_refused() -> None:
    bomb = _tarball(_study(**{f"other/{i}": b"" for i in range(rj._MAX_MEMBERS)}))
    with pytest.raises(rj.JobRefused, match="entries"):
        rj._study_files(bomb, "studies/s1")


def test_the_unpacked_cap_counts_headers_and_padding(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _tarball(_study())
    _, unpacked = _entries(archive)
    # The pax global header, the top directory and five files: 2 + 1 + 5 * 2 blocks.
    assert unpacked == 13 * 512
    monkeypatch.setattr(rj, "_MAX_UNPACKED_BYTES", unpacked)
    assert "PREREG.md" in rj._study_files(archive, "studies/s1")
    monkeypatch.setattr(rj, "_MAX_UNPACKED_BYTES", unpacked - 1)
    with pytest.raises(rj.JobRefused, match="unpacks to more than"):
        rj._study_files(archive, "studies/s1")


def test_nothing_is_extracted_from_an_archive_that_fails_a_check(monkeypatch: pytest.MonkeyPatch) -> None:
    extracted: list[str] = []
    real = tarfile.TarFile.extractfile
    monkeypatch.setattr(tarfile.TarFile, "extractfile", lambda self, m: extracted.append(m.name) or real(self, m))
    archive = _tarball(_study(), link="zzz/link")  # the study comes first, the bad entry last
    monkeypatch.setattr(rj, "_MAX_MEMBERS", _entries(archive)[0] - 1)
    with pytest.raises(rj.JobRefused):
        rj._study_files(archive, "studies/s1")
    assert extracted == []


def test_a_second_start_of_the_same_job_is_refused(github: FakeGitHub, aws: Any) -> None:
    aws[2].add_client_error("create_training_job", service_error_code="ResourceInUse")
    status, text = _start(aws)
    assert status == "error" and "already exists" in text


def test_status_and_stop_reach_only_this_deployments_jobs(aws: Any) -> None:
    tool, stub = _tool(aws), aws[2]
    for action in ("status", "stop"):
        for foreign in ("other-dev-abc1234-primary", "lab-devx-abc1234-primary", "lab-dev", ""):
            out = tool(action=action, job=foreign)
            assert out["status"] == "error" and "lab-dev-*" in out["content"][0]["text"]
    end = datetime(2026, 12, 14, tzinfo=timezone.utc)
    stub.add_response(
        "describe_training_job",
        {
            "TrainingJobName": NAME, "TrainingJobArn": "arn:x", "TrainingJobStatus": "Failed",
            "SecondaryStatus": "Failed", "FailureReason": "AlgorithmError: run.py exited with 3",
            "TrainingEndTime": end, "CreationTime": end, "ModelArtifacts": {"S3ModelArtifacts": "s3://b/k"},
            "AlgorithmSpecification": {"TrainingInputMode": "File"},
            "ResourceConfig": {"VolumeSizeInGB": 30}, "StoppingCondition": {},
        },
        {"TrainingJobName": NAME},
    )
    stub.add_response("stop_training_job", {}, {"TrainingJobName": NAME})
    status = json.loads(tool(action="status", job=NAME)["content"][0]["text"])
    assert status == {
        "job": NAME, "status": "Failed", "secondary_status": "Failed",
        "failure_reason": "AlgorithmError: run.py exited with 3", "end_time": end.isoformat(), "output": "s3://b/k",
    }
    assert json.loads(tool(action="stop", job=NAME)["content"][0]["text"]) == {"job": NAME, "stopping": True}


def _names(values: dict[str, str], **kw: Any) -> set[str]:
    tools = build_tools(Config(values=values), RuntimeContext(event=None), sandbox=None, **kw)
    return {str(getattr(t, "tool_name", "")) for t in tools}


@pytest.fixture
def no_mcp(monkeypatch: pytest.MonkeyPatch) -> None:
    import strandly.mcp_clients as mcp_clients

    monkeypatch.setattr(mcp_clients, "build_mcp_clients", lambda config: [])


@pytest.mark.usefixtures("no_mcp")
def test_tool_is_for_the_top_agent_with_full_configuration() -> None:
    assert "run_job" in _names(VALUES)
    assert "run_job" not in _names(VALUES, spawn_depth=1)
    assert "run_job" not in _names(VALUES, allowed_tools=frozenset({"use_github", "run_job"}))


@pytest.mark.usefixtures("no_mcp")
@pytest.mark.parametrize(
    "change",
    [
        {"STRANDLY_GITHUB_TOKEN": ""},
        {"STRANDLY_JOB_ROLE_ARN": ""},
        {"STRANDLY_JOB_BUCKET": ""},
        {"STRANDLY_JOB_IMAGE": ""},
        {"STRANDLY_TEST_MANAGED_BY_VALUE": ""},
        {"STRANDLY_TEST_MANAGED_BY_VALUE": "x" * 33},
        {"STRANDLY_JOB_ROLE_ARN": "role/lab"},
        {"STRANDLY_JOB_INSTANCE_TYPES": "m5.large"},
        {"STRANDLY_JOB_INSTANCE_TYPES": "ml.m5.large,"},
        {"STRANDLY_JOB_MAX_RUNTIME_HOURS": "0"},
        {"STRANDLY_JOB_MAX_RUNTIME_HOURS": "673"},
        {"STRANDLY_JOB_MAX_RUNTIME_HOURS": "1.5"},
        {"STRANDLY_JOB_MAX_INSTANCES": "-1"},
        {"STRANDLY_JOB_MAX_INSTANCES": "many"},
    ],
)
def test_tool_is_absent_without_valid_configuration(change: dict[str, str]) -> None:
    assert "run_job" not in _names({**VALUES, **change})


def test_caps_default_small_and_follow_configuration() -> None:
    settings = rj.job_settings(Config(values=dict(VALUES)))
    assert settings is not None
    assert (settings.max_runtime_hours, settings.max_instances) == (24, 1)
    assert settings.instance_types == {"ml.m5.large", "ml.m5.xlarge"}
    custom = rj.job_settings(
        Config(values={**VALUES, "STRANDLY_JOB_MAX_INSTANCES": "4", "STRANDLY_JOB_INSTANCE_TYPES": "ml.g5.xlarge"})
    )
    assert custom is not None and custom.max_instances == 4 and custom.instance_types == {"ml.g5.xlarge"}
