"""``run_job``: a maintainer's approval starts a job of the study, within its budget, and records it.

GitHub is a fake answering REST paths. S3 is a fake bucket that keeps objects and honours
``IfNoneMatch``. SageMaker is a real botocore client under ``Stubber``, so every request is checked
against the service model.
"""

from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
import tarfile
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

import boto3
import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from strandly.core.config import Config
from strandly.core.context import RuntimeContext
from strandly.tools import run_job as rj
from strandly.tools.toolset import build_tools

SHA = "abc1234" + "0" * 33
OTHER_SHA = "def5678" + "0" * 33
OLD_SHA = "1111111" + "0" * 33
REPO = "example-org/program"
PR_URL = f"https://github.com/{REPO}/pull/7"
NAME = f"lab-dev-{SHA[:7]}-t1"
BUCKET = "lab-dev-evidence-111111111111"
LEDGER = f"ledger/{REPO}/7/"
NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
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


def _plan(spec: dict[str, Any] | str = SPEC, name: str = "t1") -> bytes:
    body = spec if isinstance(spec, str) else json.dumps(spec)
    return f"# Notebook\n\n## T1: first\n\n```job {name}\n{body}\n```\n".encode()


def _card(budget: Any = 20) -> bytes:
    body = budget if isinstance(budget, str) else json.dumps({"instance_hours": budget})
    return f"# Study: s1\n\n## Budget\n```budget\n{body}\n```\nThe first design reserves 1.\n".encode()


def _study(**overrides: bytes | None) -> dict[str, bytes | None]:
    files: dict[str, bytes | None] = {
        "studies/s1/STUDY.md": _card(),
        "studies/s1/NOTEBOOK.md": _plan(),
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
        # STUDY.md as the contents API serves it, by commit: None is a 404, a dict is the raw answer.
        self.cards: dict[str, bytes | dict[str, Any] | None] = {SHA: _card()}
        self.card_reads: list[tuple[str, str]] = []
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
        if path.startswith(f"/repos/{REPO}/contents/"):
            file, _, ref = path.removeprefix(f"/repos/{REPO}/contents/").partition("?ref=")
            self.card_reads.append((urllib.parse.unquote(file), ref))
            card = self.cards.get(ref)
            if isinstance(card, bytes):
                return {"type": "file", "encoding": "base64", "size": len(card), "content": base64.b64encode(card).decode()}
            if card is not None:
                return card
            raise urllib.error.HTTPError(path, 404, "Not Found", None, None)  # type: ignore[arg-type]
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
        self.objects: dict[str, bytes] = {}
        self.puts: list[dict[str, Any]] = []
        self.lists = 0
        # Runs after each write, with its key: another start writing its entry at the same time, or time passing.
        self.after_put: Any = lambda s3, key: None

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, IfNoneMatch: str = "") -> dict[str, Any]:
        assert Bucket == BUCKET
        if IfNoneMatch == "*" and Key in self.objects:
            raise ClientError({"Error": {"Code": "PreconditionFailed", "Message": "Precondition failed"}}, "PutObject")
        self.puts.append({"Key": Key, "Body": Body, "IfNoneMatch": IfNoneMatch})
        self.objects[Key] = Body
        self.after_put(self, Key)
        return {}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        assert Bucket == BUCKET
        return {"Body": io.BytesIO(self.objects[Key])}

    def list_objects_v2(self, *, Bucket: str, Prefix: str, ContinuationToken: str = "0") -> dict[str, Any]:
        """S3's pages: at most 1,000 keys each, in key order."""
        assert Bucket == BUCKET
        self.lists += 1
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        start = int(ContinuationToken)
        page = {"Contents": [{"Key": k} for k in keys[start:start + 1000]], "IsTruncated": start + 1000 < len(keys)}
        return {**page, "NextContinuationToken": str(start + 1000)} if page["IsTruncated"] else page

    def entry(self, job: str = NAME) -> dict[str, Any]:
        return json.loads(self.objects[f"{LEDGER}{job}.json"])


def _entry(job: str, *, minutes: int = 60, count: int = 1, age: timedelta = timedelta(hours=1), **extra: Any) -> dict[str, Any]:
    """A ledger entry that an earlier start wrote."""
    return {
        "job": job, "repo": REPO, "pr": 7, "sha": OLD_SHA, "study": "studies/s1", "spec": job.rsplit("-", 1)[1],
        "phase": "explore", "approver": "pi-maint", "approval": OLD_SHA, "args": {"seed": 1},
        "instance_type": "ml.m5.large", "instance_count": count, "max_runtime_minutes": minutes,
        "created": (NOW - age).strftime("%Y-%m-%dT%H:%M:%SZ"), **extra,
    }


def _seed(s3: FakeS3, *entries: dict[str, Any]) -> None:
    for entry in entries:
        s3.objects[f"{LEDGER}{entry['job']}.json"] = json.dumps(entry).encode()


def _describe(stub: Stubber, job: str, status: str = "", count: int = 0, **times: int) -> None:
    """Queue SageMaker's answer for one job: ``status`` empty means that SageMaker does not know it."""
    if not status:
        stub.add_client_error(
            "describe_training_job", service_error_code="ValidationException",
            service_message="Requested resource not found.", expected_params={"TrainingJobName": job},
        )
        return
    answer = {
        "TrainingJobName": job, "TrainingJobArn": "arn:x", "TrainingJobStatus": status, "SecondaryStatus": status,
        "CreationTime": NOW, "AlgorithmSpecification": {"TrainingInputMode": "File"},
        "ResourceConfig": {"VolumeSizeInGB": 30, **({"InstanceCount": count} if count else {})},
        "StoppingCondition": {}, "ModelArtifacts": {"S3ModelArtifacts": f"s3://{BUCKET}/jobs/{job}/output/model.tar.gz"},
        **times,
    }
    stub.add_response("describe_training_job", answer, {"TrainingJobName": job})


def _expect_start(stub: Stubber, seeded: tuple[tuple[Any, ...], ...] = (), request: dict[str, Any] | None = None) -> None:
    """Queue SageMaker's answers to one start: the count, the count with the new entry, and the creation."""
    for described in seeded:
        _describe(stub, *described)
    for described in seeded:
        _describe(stub, *described)
    _describe(stub, NAME)
    stub.add_response("create_training_job", {"TrainingJobArn": "arn:x"}, request)


class Clock:
    now = NOW


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(rj, "_now", lambda: fake.now)
    return fake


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
    args = {"pr_url": PR_URL, "study": "studies/s1", "spec": "t1", **kw}
    out = _tool(aws)(action="start", **args)
    return out["status"], out["content"][0]["text"]


def _expected_request(phase: str = "explore", approval: str = SHA) -> dict[str, Any]:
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
            {"Key": "spec", "Value": "t1"},
            {"Key": "phase", "Value": phase},
            {"Key": "approver", "Value": "pi-maint"},
            {"Key": "approval", "Value": approval},
        ],
    }


def _members(archive: bytes) -> dict[str, bytes]:
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        return {m.name: tar.extractfile(m).read() for m in tar if m.isfile()}  # type: ignore[union-attr]


def test_maintainer_approval_at_head_starts_the_job(github: FakeGitHub, aws: Any) -> None:
    s3, _, stub = aws
    _expect_start(stub, request=_expected_request())
    status, text = _start(aws)
    assert status == "success", text
    out = json.loads(text)
    assert (out["job"], out["sha"], out["phase"], out["spec"]) == (NAME, SHA, "explore", "t1")
    assert (out["approver"], out["approval"]) == ("pi-maint", SHA)
    assert out["instance"] == "1 x ml.m5.xlarge" and out["max_runtime_minutes"] == 60
    assert out["output"] == f"s3://lab-dev-evidence-111111111111/jobs/{NAME}/output/model.tar.gz"
    assert out["budget"] == {"instance_hours": 20, "used": 0, "reserved": 1, "left": 19}
    assert "check job" in out["next"] and "run_job list" in out["next"]
    # The ledger entry comes first, written only if its key is new; then the code.
    ledger, code = s3.puts
    assert (ledger["Key"], ledger["IfNoneMatch"]) == (f"{LEDGER}{NAME}.json", "*")
    assert json.loads(ledger["Body"]) == {
        "job": NAME, "repo": REPO, "pr": 7, "sha": SHA, "study": "studies/s1", "spec": "t1", "phase": "explore",
        "approver": "pi-maint", "approval": SHA, "args": SPEC["args"], "instance_type": "ml.m5.xlarge",
        "instance_count": 1, "max_runtime_minutes": 60, "created": "2026-12-17T12:00:00Z",
    }
    assert (code["Key"], code["IfNoneMatch"]) == (f"code/{NAME}/sourcedir.tar.gz", "*")
    # Only the study directory ships, flattened, plus the launcher; the archive is reproducible.
    assert set(_members(code["Body"])) == {"STUDY.md", "NOTEBOOK.md", "run.py", "analyze.py", "strandly_job.py"}
    assert code["Body"][4:8] == b"\0\0\0\0"  # gzip header mtime
    assert github.card_reads == [("studies/s1/STUDY.md", SHA)]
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
        (lambda g: setattr(g, "reviews", [_review("owner")]), "changed while"),
        (lambda g: g.reviews.append(_review("owner", sha=OTHER_SHA)), "changed while"),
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
    return _plan({**SPEC, **change})


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        (lambda g: setattr(g, "reviews", []), "No repository admin or maintainer"),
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
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/NOTEBOOK.md": None}))), "no NOTEBOOK.md at the head commit"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/NOTEBOOK.md": _plan(name="other")}))),
         "exactly one ```job t1"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/run.py": None}))), "does not exist"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/NOTEBOOK.md": _spec(entrypoint="../run.py")}))),
         "relative .py path"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/NOTEBOOK.md": _spec(entrypoint="/run.py")}))),
         "relative .py path"),
        (lambda g: setattr(g, "archive", _tarball(_study(), link="studies/s1/data.csv")), "link or special file"),
        (lambda g: setattr(g, "archive", _tarball(_study(), member="../escape.py")), "unsafe path"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/strandly_job.py": b""}))), "clashes"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/strandly_job.py/x.txt": b"x"}))),
         "clashes"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/NOTEBOOK.md": _spec(instance_type="ml.p5.48xlarge")}))),
         "is not allowed"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/NOTEBOOK.md": _spec(instance_count=2)}))),
         "instance_count must be"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/NOTEBOOK.md": _spec(max_runtime_minutes=1441)}))),
         "max_runtime_minutes must be"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/NOTEBOOK.md": _spec(instance_count=True)}))),
         "instance_count must be"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/NOTEBOOK.md": _spec(args={"a": [1]})}))),
         "args must be"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/NOTEBOOK.md": _spec(image="x")}))),
         "nothing else"),
        (lambda g: setattr(g, "archive", _tarball(_study(**{"studies/s1/NOTEBOOK.md": _plan('{"seed": NaN}')}))),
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
        ({"spec": ""}, "spec is required"),
        ({"phase": "confirm"}, "phase must be explore or validate"),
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
    _expect_start(aws[2])
    status, text = _start(aws, study=study)
    assert status == "success", text
    assert f"code/{NAME}/sourcedir.tar.gz" in aws[0].objects and aws[0].entry()["study"] == study
    assert github.card_reads == [(f"{study}/STUDY.md", SHA)]


def _entries(archive: bytes) -> tuple[int, int]:
    """(entries, unpacked bytes up to the end of the last entry) of an archive."""
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        members = tar.getmembers()
        return len(members), tar.offset


def test_the_entry_cap_counts_every_archive_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _tarball(_study())
    count, _ = _entries(archive)
    monkeypatch.setattr(rj, "_MAX_MEMBERS", count)
    assert set(rj._study_files(archive, "studies/s1")) == {"STUDY.md", "NOTEBOOK.md", "run.py", "analyze.py"}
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
    # The pax global header, the top directory and six files: 2 + 1 + 6 * 2 blocks.
    assert unpacked == 15 * 512
    monkeypatch.setattr(rj, "_MAX_UNPACKED_BYTES", unpacked)
    assert "NOTEBOOK.md" in rj._study_files(archive, "studies/s1")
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


def test_a_retried_create_whose_first_attempt_succeeded_keeps_its_entry_and_counts(github: FakeGitHub, aws: Any) -> None:
    s3, _, stub = aws
    # The first attempt created the job, its answer was lost, and the retry got ResourceInUse.
    _describe(stub, NAME)
    stub.add_client_error("create_training_job", service_error_code="ResourceInUse")
    status, text = _start(aws)
    assert status == "error" and f"SageMaker already has the job {NAME}" in text and "run_job status" in text
    assert "cancelled" not in s3.entry() and [put["Key"] for put in s3.puts][-1] == f"code/{NAME}/sourcedir.tar.gz"
    _describe(stub, NAME, "InProgress")
    out = json.loads(_tool(aws)(action="list", pr_url=PR_URL, study="studies/s1")["content"][0]["text"])
    assert [(j["status"], j["hours"]) for j in out["jobs"]] == [("InProgress", 1)] and out["budget"]["reserved"] == 1


def test_an_unknown_create_outcome_keeps_the_entry_and_reserves_for_20_minutes(
    github: FakeGitHub, aws: Any, clock: Clock
) -> None:
    from botocore.exceptions import ReadTimeoutError

    s3, sagemaker, stub = aws

    def timeout(**kw: Any) -> None:
        raise ReadTimeoutError(endpoint_url="https://api.sagemaker.us-west-2.amazonaws.com")

    sagemaker.create_training_job = timeout
    _describe(stub, NAME)
    assert _start(aws) == ("error", "run_job start failed (ReadTimeoutError); check status first.")
    assert "cancelled" not in s3.entry()
    tool = _tool(aws)
    for minutes, hours in ((19, 1), (20, 0)):
        clock.now = NOW + timedelta(minutes=minutes)
        _describe(stub, NAME)
        out = json.loads(tool(action="list", pr_url=PR_URL, study="studies/s1")["content"][0]["text"])
        assert [(j["status"], j["hours"]) for j in out["jobs"]] == [("NotFound", hours)]


def test_code_that_exists_is_never_replaced(github: FakeGitHub, aws: Any) -> None:
    s3, _, stub = aws
    s3.objects[f"code/{NAME}/sourcedir.tar.gz"] = b"older code"
    _describe(stub, NAME)
    assert _start(aws) == ("error", "That job already exists: each (commit, spec) pair runs once.")
    assert s3.objects[f"code/{NAME}/sourcedir.tar.gz"] == b"older code"
    assert s3.entry()["cancelled"] == "AWS refused the call (PreconditionFailed)"


def test_a_start_past_its_create_deadline_cancels_and_refuses(github: FakeGitHub, aws: Any, clock: Clock) -> None:
    s3, _, stub = aws
    creates: list[Any] = []
    aws[1].create_training_job = lambda **kw: creates.append(kw)

    def slow(s3: FakeS3, key: str) -> None:
        if key.startswith("code/"):
            clock.now = NOW + timedelta(minutes=10, seconds=1)

    s3.after_put = slow
    _describe(stub, NAME)
    status, text = _start(aws)
    assert status == "error" and text.startswith("More than 10 minutes passed after the ledger entry was written")
    assert "push a commit first" in text and creates == []
    assert s3.entry()["cancelled"].startswith("More than 10 minutes passed")


def test_a_start_at_its_create_deadline_creates_the_job(github: FakeGitHub, aws: Any, clock: Clock) -> None:
    s3, _, stub = aws

    def slow(s3: FakeS3, key: str) -> None:
        if key.startswith("code/"):
            clock.now = NOW + timedelta(minutes=10)

    s3.after_put = slow
    _expect_start(stub)
    assert _start(aws)[0] == "success" and "cancelled" not in s3.entry()


def test_a_second_start_of_the_same_job_is_refused_by_the_ledger(github: FakeGitHub, aws: Any) -> None:
    s3, _, stub = aws
    _seed(s3, _entry(NAME, sha=SHA))
    _describe(stub, NAME, "Completed", BillableTimeInSeconds=60)
    status, text = _start(aws)
    assert (status, text) == ("error", "That job already exists: each (commit, spec) pair runs once.")
    assert s3.puts == [] and s3.entry()["sha"] == SHA


@pytest.mark.parametrize(
    ("reviews", "phase", "expected"),
    [
        ([_review("pi-maint", sha=OLD_SHA)], "explore", ("pi-maint", OLD_SHA)),
        ([_review("pi-maint", sha=OLD_SHA), _review("owner", sha=OTHER_SHA)], "explore", ("owner", OTHER_SHA)),
        ([_review("owner", sha=OTHER_SHA), _review("pi-maint", sha=OLD_SHA)], "explore", ("pi-maint", OLD_SHA)),
        ([_review("pi-maint", sha=OLD_SHA), _review("writer"), _review("lab-bot")], "explore", ("pi-maint", OLD_SHA)),
        ([_review("pi-maint", sha=OLD_SHA), _review("pi-maint", "COMMENTED")], "explore", ("pi-maint", OLD_SHA)),
        # A maintainer whose latest approval was dismissed approves nothing, an older one included.
        ([_review("owner", sha=OLD_SHA), _review("pi-maint", sha=OTHER_SHA), _review("pi-maint", "DISMISSED")],
         "explore", ("owner", OLD_SHA)),
        ([_review("pi-maint", sha=OLD_SHA), _review("owner", "CHANGES_REQUESTED", OLD_SHA)], "explore",
         "Maintainer owner requested changes"),
        ([], "explore", "has approved this study"),
        ([_review("pi-maint")], "validate", ("pi-maint", SHA)),
        ([_review("pi-maint", sha=OLD_SHA)], "validate", "approved head commit abc1234"),
        ([_review("pi-maint"), _review("owner", "CHANGES_REQUESTED", OLD_SHA)], "validate",
         "Maintainer owner requested changes"),
        # Only a maintainer's latest decision counts: a dismissed or replaced head approval never does.
        ([_review("pi-maint"), _review("pi-maint", "DISMISSED")], "validate", "approved head commit abc1234"),
        ([_review("pi-maint"), _review("pi-maint", sha=OLD_SHA)], "validate", "approved head commit abc1234"),
        ([_review("pi-maint"), _review("pi-maint", sha=OLD_SHA), _review("owner")], "validate", ("owner", SHA)),
        ([_review("owner"), _review("pi-maint", sha=OLD_SHA)], "validate", ("owner", SHA)),
    ],
)
def test_the_approval_rule_of_each_phase(github: FakeGitHub, reviews: list[Any], phase: str, expected: Any) -> None:
    github.reviews = reviews
    if isinstance(expected, tuple):
        assert rj._authorize(REPO, 7, SHA, "ghp_test", phase) == expected
    else:
        with pytest.raises(rj.JobRefused, match=expected):
            rj._authorize(REPO, 7, SHA, "ghp_test", phase)


def test_without_an_approval_explore_says_that_it_covers_the_study_and_its_budget(github: FakeGitHub, aws: Any) -> None:
    github.reviews = []
    assert _start(aws) == (
        "error",
        "No repository admin or maintainer (other than the agent) has approved this study. "
        "The PI's approving review of the study PR approves STUDY.md and its budget.",
    )


def test_explore_runs_on_an_approval_at_an_older_commit_and_the_notebook_at_head(github: FakeGitHub, aws: Any) -> None:
    # The PI approved the study at OLD_SHA. Later pushes added the test plan and its job block.
    github.reviews = [_review("pi-maint", sha=OLD_SHA)]
    github.cards = {OLD_SHA: _card(5)}
    _expect_start(aws[2], request=_expected_request(approval=OLD_SHA))
    status, text = _start(aws)
    assert status == "success", text
    out = json.loads(text)
    assert (out["sha"], out["approval"], out["approver"]) == (SHA, OLD_SHA, "pi-maint")
    assert out["budget"] == {"instance_hours": 5, "used": 0, "reserved": 1, "left": 4}
    assert github.card_reads == [("studies/s1/STUDY.md", OLD_SHA)]
    assert aws[0].entry()["approval"] == OLD_SHA


@pytest.mark.parametrize(("billable", "fits"), [(1800, True), (2400, False)])
def test_the_budget_is_read_at_the_approval_and_a_raised_budget_at_head_has_no_effect(
    github: FakeGitHub, aws: Any, billable: int, fits: bool
) -> None:
    s3, _, stub = aws
    github.reviews = [_review("pi-maint", sha=OLD_SHA)]
    github.cards = {OLD_SHA: _card(1.5), SHA: _card(100)}
    _seed(s3, _entry("lab-dev-1111111-t0", minutes=60))
    seeded = (("lab-dev-1111111-t0", "Completed", 0, {"BillableTimeInSeconds": billable}),)
    if fits:  # 0.5 used + 1 reserved = 1.5: a job may fill the budget exactly
        for job, status, count, times in seeded * 2:
            _describe(stub, job, status, count, **times)
        _describe(stub, NAME)
        stub.add_response("create_training_job", {"TrainingJobArn": "arn:x"})
        assert _start(aws)[0] == "success"
        return
    _describe(stub, *seeded[0][:3], **seeded[0][3])
    assert _start(aws) == (
        "error",
        "The job reserves 1 instance-hours. The study has used 0.667 and reserved 0 of its 1.5 instance-hours, "
        "so 0.833 are left. Ask the PI to raise the budget in STUDY.md and approve that commit.",
    )
    assert s3.puts == [] and github.card_reads == [("studies/s1/STUDY.md", OLD_SHA)]


@pytest.mark.parametrize(
    ("card", "message"),
    [
        (None, "The study has no STUDY.md at the approved commit abc1234."),
        (b"# Study\n", "STUDY.md at the approved commit abc1234 must hold exactly one ```budget block; it holds 0."),
        (_card() + _card(), "it holds 2"),
        (_card('{"instance_hours": NaN}'), "is not strict JSON"),
        (_card('{"instance_hours": 1, "instance_hours": 2}'), "not strict JSON (duplicate key)"),
        (_card('{"instance_hours": 5, "seeds": 3}'), 'must be {"instance_hours": <h>}'),
        (_card(0), "above 0 and at most 100"),
        (_card(-1), "above 0 and at most 100"),
        (_card(100.5), "above 0 and at most 100"),
        (_card(True), "above 0 and at most 100"),
        (_card('"5"'), "above 0 and at most 100"),
        ([{"type": "file"}], "must be a file of at most 256 KB"),
        ({"type": "file", "encoding": "none", "size": 2_000_000}, "must be a file of at most 256 KB"),
    ],
)
def test_a_missing_or_malformed_budget_is_refused(github: FakeGitHub, aws: Any, card: Any, message: str) -> None:
    github.cards = {SHA: card}
    status, text = _start(aws)
    assert status == "error" and message in text and "abc1234" in text, text
    assert aws[0].puts == []


def test_validate_needs_an_approval_at_head_and_runs_a_validation_md_job(github: FakeGitHub, aws: Any) -> None:
    github.reviews, github.cards = [_review("pi-maint", sha=OLD_SHA)], {OLD_SHA: _card(), SHA: _card()}
    status, text = _start(aws, phase="validate")
    assert status == "error" and "approved head commit abc1234" in text
    github.reviews.append(_review("pi-maint"))
    status, text = _start(aws, phase="validate")
    assert status == "error" and "no VALIDATION.md at the head commit" in text
    github.archive = _tarball(_study(**{"studies/s1/VALIDATION.md": _plan({**SPEC, "args": {"seed": 101}})}))
    _expect_start(aws[2], request=_expected_request("validate"))
    status, text = _start(aws, phase="Validate")
    assert status == "success", text
    assert (json.loads(text)["phase"], json.loads(text)["approval"]) == ("validate", SHA)
    assert (aws[0].entry()["phase"], aws[0].entry()["args"]) == ("validate", {"seed": 101})


def test_a_concurrent_start_found_by_write_then_check_is_refused_and_cancelled(github: FakeGitHub, aws: Any) -> None:
    s3, _, stub = aws
    github.cards = {SHA: _card(1.5)}
    other = "lab-dev-abc1234-t2"
    # Both starts saw an empty ledger. Each fits the budget alone, but not both.
    s3.after_put = lambda s3, key: key.startswith("ledger/") and _seed(s3, _entry(other, age=timedelta(0), sha=SHA))
    _describe(stub, NAME)
    _describe(stub, other)
    message = "Another start took the rest of the budget; start again."
    assert _start(aws) == ("error", f"{message} {rj._CANCELLED}")
    assert [put["Key"] for put in s3.puts] == [f"{LEDGER}{NAME}.json"] * 2  # the entry, then its cancellation
    assert s3.entry()["cancelled"] == message and "cancelled" not in s3.entry(other)


def test_an_aws_refusal_to_create_the_job_cancels_its_entry(github: FakeGitHub, aws: Any) -> None:
    _describe(aws[2], NAME)
    aws[2].add_client_error("create_training_job", service_error_code="ResourceLimitExceeded", service_message="quota")
    assert _start(aws) == ("error", f"AWS refused the call (ResourceLimitExceeded): quota {rj._CANCELLED}")
    assert aws[0].entry()["cancelled"] == "AWS refused the call (ResourceLimitExceeded)"


def _many(aws: Any, count: int) -> None:
    """``count`` cancelled entries whose jobs SageMaker does not know: they count 0."""
    _seed(aws[0], *(_entry(f"lab-dev-1111111-x{i:04d}", cancelled="x") for i in range(count)))
    missing = ClientError({"Error": {"Code": "ValidationException", "Message": "not found"}}, "DescribeTrainingJob")

    def describe(TrainingJobName: str) -> Any:
        if TrainingJobName == NAME:
            return {"TrainingJobStatus": "InProgress"}
        raise missing

    aws[1].describe_training_job = describe


def test_a_pr_with_999_entries_starts_its_1000th_job(github: FakeGitHub, aws: Any) -> None:
    _many(aws, 999)
    aws[1].create_training_job = lambda **kw: None
    status, text = _start(aws)
    assert status == "success", text
    assert len([k for k in aws[0].objects if k.startswith(LEDGER)]) == 1000 and aws[0].lists == 2


def test_a_pr_with_1000_entries_refuses_and_list_still_reads_every_entry(github: FakeGitHub, aws: Any) -> None:
    _many(aws, 1000)
    status, text = _start(aws)
    assert (status, text) == (
        "error", f"{REPO}#7 has 1000 ledger entries, the most a PR can have. No more jobs can start."
    )
    assert aws[0].puts == []
    # Two starts at 999 entries both write: each finds 1,001 after its write, cancels and refuses.
    _seed(aws[0], _entry("lab-dev-1111111-y", age=timedelta(0)))
    out = json.loads(_tool(aws)(action="list", pr_url=PR_URL)["content"][0]["text"])
    assert len(out["jobs"]) == 1001 and aws[0].lists == 3  # one page, then two pages


def test_a_start_that_finds_more_than_1000_entries_after_its_write_cancels(github: FakeGitHub, aws: Any) -> None:
    _many(aws, 999)
    # Another start at 999 entries wrote its entry at the same time.
    other = _entry("lab-dev-1111111-y", age=timedelta(0))
    aws[0].after_put = lambda s3, key: key == f"{LEDGER}{NAME}.json" and _seed(s3, other)
    status, text = _start(aws)
    assert status == "error" and text.startswith(f"{REPO}#7 has more than 1000 ledger entries") and rj._CANCELLED in text
    assert "cancelled" in aws[0].entry() and not any(k.startswith("code/") for k in aws[0].objects)


def test_list_counts_every_entry_by_the_rules_and_writes_nothing(github: FakeGitHub, aws: Any) -> None:
    s3, _, stub = aws
    jobs = [f"lab-dev-1111111-{c}" for c in "abcdefghij"]
    _seed(
        s3,
        _entry(jobs[0], count=2, age=timedelta(hours=5)),  # ended: billable time x instance count
        _entry(jobs[1], count=3, age=timedelta(hours=4)),  # ended: no billable time, so training time
        _entry(jobs[2], age=timedelta(hours=3)),  # ended: no time at all
        _entry(jobs[3], minutes=120, age=timedelta(hours=2)),  # running: the reservation
        _entry(jobs[4], minutes=30, age=timedelta(minutes=30)),  # stopping: the reservation
        _entry(jobs[5], minutes=90, age=timedelta(minutes=19, seconds=59)),  # unknown to SageMaker, new: the reservation
        _entry(jobs[6], age=timedelta(minutes=20)),  # unknown to SageMaker, old: 0
        _entry(jobs[7], age=timedelta(minutes=1), cancelled="AWS refused the call (X)"),  # unknown and cancelled: 0
        _entry(jobs[8], age=timedelta(hours=6), study="studies/other"),  # another study's budget
        # Cancelled, but SageMaker has the job: it counts by its status.
        _entry(jobs[9], minutes=30, age=timedelta(minutes=2), cancelled="AWS refused the call (Throttling)"),
    )
    _describe(stub, jobs[0], "Completed", 2, BillableTimeInSeconds=1800, TrainingTimeInSeconds=2000)
    _describe(stub, jobs[1], "Failed", TrainingTimeInSeconds=360)
    _describe(stub, jobs[2], "Stopped")
    _describe(stub, jobs[3], "InProgress")
    _describe(stub, jobs[4], "Stopping")
    _describe(stub, jobs[5])
    _describe(stub, jobs[6])
    _describe(stub, jobs[7])
    _describe(stub, jobs[8], "Completed", BillableTimeInSeconds=3600)
    _describe(stub, jobs[9], "InProgress")
    out = json.loads(_tool(aws)(action="list", pr_url=PR_URL, study="studies/s1/")["content"][0]["text"])
    assert [(j["job"][-1], j["status"], j["hours"]) for j in out["jobs"]] == [
        ("i", "Completed", 1), ("a", "Completed", 1), ("b", "Failed", 0.3), ("c", "Stopped", 0),
        ("d", "InProgress", 2), ("e", "Stopping", 0.5), ("g", "NotFound", 0), ("f", "NotFound", 1.5),
        ("j", "InProgress", 0.5), ("h", "Cancelled", 0),
    ]
    assert out["jobs"][1] == {
        "job": jobs[0], "phase": "explore", "sha": OLD_SHA, "spec": "a", "args": {"seed": 1},
        "instance": "2 x ml.m5.large", "max_runtime_minutes": 60, "created": "2026-12-17T07:00:00Z",
        "status": "Completed", "hours": 1, "output": f"s3://{BUCKET}/jobs/{jobs[0]}/output/model.tar.gz",
    }
    assert out["jobs"][-1]["output"] is None and out["pr"] == f"{REPO}#7"
    assert out["budget"] == {
        "instance_hours": 20, "used": 1.3, "reserved": 4.5, "left": 14.2, "approval": SHA, "approver": "pi-maint",
    }
    assert s3.puts == []


def test_list_reads_a_closed_pr_and_gives_the_reason_when_there_is_no_budget(github: FakeGitHub, aws: Any) -> None:
    github.pr.update(state="closed")
    tool = _tool(aws)
    assert json.loads(tool(action="list", pr_url=PR_URL)["content"][0]["text"]) == {"pr": f"{REPO}#7", "jobs": []}
    github.reviews = []
    out = json.loads(tool(action="list", pr_url=PR_URL, study="studies/s1")["content"][0]["text"])
    assert out["budget"] is None and "has approved this study" in out["budget_reason"]
    assert aws[0].puts == [] and github.card_reads == []


def test_status_and_stop_reach_only_this_deployments_jobs(aws: Any) -> None:
    tool, stub = _tool(aws), aws[2]
    for action in ("status", "stop"):
        for foreign in ("other-dev-abc1234-primary", "lab-devx-abc1234-primary", "lab-dev", ""):
            out = tool(action=action, job=foreign)
            assert out["status"] == "error" and "lab-dev-*" in out["content"][0]["text"]
    assert "start, status, stop or list" in tool(action="run")["content"][0]["text"]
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
        {"STRANDLY_JOB_MAX_STUDY_HOURS": "0"},
        {"STRANDLY_JOB_MAX_STUDY_HOURS": "2.5"},
    ],
)
def test_tool_is_absent_without_valid_configuration(change: dict[str, str]) -> None:
    assert "run_job" not in _names({**VALUES, **change})


def test_the_aws_clients_have_explicit_timeouts_and_three_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    session = boto3.Session(region_name="us-west-2", aws_access_key_id="testing", aws_secret_access_key="testing")
    monkeypatch.setattr(Config, "boto_session", lambda self: session)
    client = rj.aws_clients(Config(values=dict(VALUES)))
    for service in ("s3", "sagemaker"):
        config = client(service).meta.config
        assert (config.connect_timeout, config.read_timeout) == (10, 60)
        assert config.retries == {"mode": "standard", "total_max_attempts": 3}
        assert client(service) is client(service)


def test_caps_default_small_and_follow_configuration() -> None:
    settings = rj.job_settings(Config(values=dict(VALUES)))
    assert settings is not None
    assert (settings.max_runtime_hours, settings.max_instances, settings.max_study_hours) == (24, 1, 100)
    assert settings.instance_types == {"ml.m5.large", "ml.m5.xlarge"}
    custom = rj.job_settings(
        Config(values={**VALUES, "STRANDLY_JOB_MAX_INSTANCES": "4", "STRANDLY_JOB_INSTANCE_TYPES": "ml.g5.xlarge",
                       "STRANDLY_JOB_MAX_STUDY_HOURS": "500"})
    )
    assert custom is not None and custom.max_instances == 4 and custom.instance_types == {"ml.g5.xlarge"}
    assert custom.max_study_hours == 500
