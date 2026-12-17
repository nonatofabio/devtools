"""The ``run_job`` tool: run a study's jobs as SageMaker training jobs, within the study's budget.

Only the top agent gets it, and only with GitHub and the ``STRANDLY_JOB_*`` configuration. The model
names a pull request. GitHub's answers supply the rest: the head commit, a maintainer's approval, the
budget in ``<study>/STUDY.md`` at the approved commit, and the job spec in the plan file at the head.
Every job gets a ledger entry in the evidence bucket, and the budget counts those entries. See
docs/research-jobs.md.
"""

from __future__ import annotations

import base64
import gzip
import io
import json
import logging
import math
import re
import tarfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from strandly.core.config import (
    JOB_BUCKET,
    JOB_IMAGE,
    JOB_INSTANCE_TYPES,
    JOB_MAX_INSTANCES,
    JOB_MAX_RUNTIME_HOURS,
    JOB_MAX_STUDY_HOURS,
    JOB_ROLE_ARN,
    MANAGED_BY_VALUE,
)
from strandly.ops.github import open_github
from strandly.tools.github_client import GITHUB_REST_URL, _get_token, _rest_call, resolve_self_login
from strandly.tools.github_guardrails import _target_allowed

if TYPE_CHECKING:
    from strandly.core.config import Config, GitHubSettings

logger = logging.getLogger(__name__)

RUN_JOB_TOOL_NAME = "run_job"
LAUNCHER_NAME = "strandly_job.py"
#: The tags on every job, in this order; the agent's IAM grant allows exactly these keys.
JOB_TAG_KEYS = ("ManagedBy", "repo", "pr", "sha", "study", "spec", "phase", "approver", "approval")
#: The file in the study directory that holds a phase's job blocks, at the head commit.
PLAN_FILES = {"explore": "NOTEBOOK.md", "validate": "VALIDATION.md"}
STUDY_CARD = "STUDY.md"
DEFAULT_INSTANCE_TYPES = "ml.m5.large,ml.m5.xlarge"
DEFAULT_MAX_RUNTIME_HOURS = 24
DEFAULT_MAX_INSTANCES = 1
DEFAULT_MAX_STUDY_HOURS = 100
_SAGEMAKER_MAX_RUNTIME_HOURS = 28 * 24
_VOLUME_GB = 30
_MAX_ARCHIVE_BYTES = 100 * 2**20
_MAX_UNPACKED_BYTES = 1024 * 2**20
_MAX_STUDY_BYTES = 20 * 2**20
# Every entry costs a header and memory to parse, whatever its size.
_MAX_MEMBERS = 20_000
_TAR_BLOCK = 512
_MAX_TAG_VALUE = 256
_MAX_CARD_BYTES = 256 * 2**10
_MAX_LEDGER_ENTRIES = 1000
# A start creates its job at most this long after it wrote the ledger entry, else it cancels the entry.
_CREATE_DEADLINE = timedelta(minutes=10)
# A ledger entry whose job SageMaker does not know reserves its hours this long. The deadline, plus
# the create call's own timeouts and retries (below), ends well inside it.
_NOT_FOUND_GRACE = timedelta(minutes=20)
# botocore's "max_attempts" counts retries only: "total_max_attempts" counts the first attempt too.
_AWS_CONFIG = {"connect_timeout": 10, "read_timeout": 60, "retries": {"mode": "standard", "total_max_attempts": 3}}
_ENDED = frozenset({"Completed", "Failed", "Stopped"})
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
# Instance-hours are sums of fractions: ignore a rounding error in the budget check.
_EPSILON = 1e-9
_CANCELLED = "The ledger entry is cancelled, and this (commit, spec) pair cannot run again: push a commit first."
_REVIEW_PAGES = 10
_MAINTAINER_ROLES = frozenset({"admin", "maintain"})
_DECISIVE_STATES = frozenset({"APPROVED", "CHANGES_REQUESTED", "DISMISSED"})
_JOB_FIELDS = frozenset({"entrypoint", "analysis", "instance_type", "instance_count", "max_runtime_minutes"})

_PR_URL = re.compile(r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9._-]+)/pull/([0-9]+)/?")
# A path segment never starts with ".", so neither "." nor ".." can appear.
_SEGMENT = r"[A-Za-z0-9_][A-Za-z0-9._-]*"
_REL_PATH = re.compile(rf"{_SEGMENT}(?:/{_SEGMENT}){{0,15}}")
_SPEC = re.compile(r"[a-z0-9-]{1,16}")
_SHA = re.compile(r"[0-9a-f]{40}")
# SageMaker's TrainingJobName pattern (at most 63 characters).
_JOB_NAME = re.compile(r"[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}")
_ARG_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
_INSTANCE_TYPE = re.compile(r"ml\.[a-z0-9]+\.[a-z0-9]+")
_ROLE_ARN = re.compile(r"arn:aws[a-z-]*:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]{1,512}")
_BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
_JOB_BLOCK = re.compile(r"^```job[ \t]+(\S+)[ \t]*\n(.*?)^```[ \t]*$", re.M | re.S)
_BUDGET_BLOCK = re.compile(r"^```budget[ \t]*\n(.*?)^```[ \t]*$", re.M | re.S)

# The archive's entry point. The toolkit runs it from the code directory; a failure exits non-zero.
_LAUNCHER = '''"""Written by run_job: run the study entrypoint, then the analysis only if it succeeded."""
import json
import os
import subprocess
import sys

PLAN = json.loads(__PLAN__)

if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    for script, *args in PLAN:
        code = subprocess.call([sys.executable, os.path.join(here, script), *args], cwd=here)
        if code != 0:
            sys.exit(f"{script} exited with {code}")
'''


class JobRefused(Exception):
    """A refused request; the message goes back to the model."""


@dataclass(frozen=True)
class JobSettings:
    role_arn: str
    bucket: str
    image: str
    tag: str
    instance_types: frozenset[str]
    max_runtime_hours: int
    max_instances: int
    max_study_hours: int


def _positive(raw: str | None, default: int) -> int:
    value = default if raw is None else int(raw.strip())
    if value < 1:
        raise ValueError(raw)
    return value


def job_settings(config: Config) -> JobSettings | None:
    """The job settings, or ``None`` (no tool) when one is missing or invalid."""
    role, bucket, image, tag = (config.get(k) for k in (JOB_ROLE_ARN, JOB_BUCKET, JOB_IMAGE, MANAGED_BY_VALUE))
    if not (role and bucket and image and tag):
        return None
    types = frozenset(t.strip() for t in (config.get(JOB_INSTANCE_TYPES) or DEFAULT_INSTANCE_TYPES).split(","))
    try:
        hours = _positive(config.get(JOB_MAX_RUNTIME_HOURS), DEFAULT_MAX_RUNTIME_HOURS)
        instances = _positive(config.get(JOB_MAX_INSTANCES), DEFAULT_MAX_INSTANCES)
        study_hours = _positive(config.get(JOB_MAX_STUDY_HOURS), DEFAULT_MAX_STUDY_HOURS)
    except ValueError:
        hours = instances = study_hours = 0
    if not (
        _ROLE_ARN.fullmatch(role)
        and _BUCKET.fullmatch(bucket)
        and not re.search(r"\s", image)
        and len(tag) <= 32
        and _JOB_NAME.fullmatch(tag)
        and all(_INSTANCE_TYPE.fullmatch(t) for t in types)
        and 1 <= hours <= _SAGEMAKER_MAX_RUNTIME_HOURS
        and study_hours >= 1
    ):
        logger.warning("run_job is off: a STRANDLY_JOB_* value or the ManagedBy tag is invalid")
        return None
    return JobSettings(role, bucket, image, tag, types, hours, instances, study_hours)


def aws_clients(config: Config) -> Callable[[str], Any]:
    """Lazy, cached boto3 clients from the runtime's role, with explicit timeouts and retries."""
    cache: dict[str, Any] = {}

    def client(service: str) -> Any:
        if service not in cache:
            import boto3
            from botocore.config import Config as BotoConfig

            cache[service] = (config.boto_session() or boto3).client(service, config=BotoConfig(**_AWS_CONFIG))
        return cache[service]

    return client


def _target(gh: GitHubSettings, pr_url: str, study: str, *, study_required: bool) -> tuple[str, set[str], str]:
    """``(PR API path, managed owners, study)`` from the model's input, checked before GitHub is read."""
    match = _PR_URL.fullmatch(pr_url.strip())
    if not match:
        raise JobRefused("pr_url must look like https://github.com/<owner>/<repo>/pull/<number>.")
    allowed = set(gh.allowed_owners)
    if not allowed or not _target_allowed(f"{match[1]}/{match[2]}", allowed):
        raise JobRefused(f"{match[1]}/{match[2]} is not a repository this deployment manages.")
    study = study.strip().rstrip("/")
    # The study becomes a tag value, which SageMaker caps at 256 characters.
    if (study or study_required) and not (len(study) <= _MAX_TAG_VALUE and _REL_PATH.fullmatch(study)):
        raise JobRefused(
            f"study must be a relative directory in the repository, such as studies/<slug>, "
            f"of at most {_MAX_TAG_VALUE} characters."
        )
    return f"/repos/{match[1]}/{match[2]}/pulls/{match[3]}", allowed, study


def _read_pr(path: str, allowed: set[str], token: str, *, open_only: bool = True) -> tuple[str, int, str]:
    """``(base repository, number, head SHA)`` of a PR in a managed repository, open unless told."""
    pr = _rest_call("GET", path, token)
    repo, number, sha = pr["base"]["repo"]["full_name"], int(pr["number"]), pr["head"]["sha"]
    if not _target_allowed(repo, allowed):
        raise JobRefused(f"{repo} is not a repository this deployment manages.")
    if open_only and pr["state"] != "open":
        raise JobRefused(f"{repo}#{number} is {pr['state']}; only an open study PR can start a job.")
    if not (isinstance(sha, str) and _SHA.fullmatch(sha)):
        raise JobRefused("GitHub returned no head commit for the pull request.")
    return repo, number, sha


def _reviews(repo: str, number: int, token: str) -> list[Any]:
    reviews: list[Any] = []
    for page in range(1, _REVIEW_PAGES + 1):
        batch = _rest_call("GET", f"/repos/{repo}/pulls/{number}/reviews?per_page=100&page={page}", token)
        if not isinstance(batch, list):
            raise JobRefused("GitHub returned no review list.")
        reviews += batch
        if len(batch) < 100:
            return reviews
    raise JobRefused("The pull request has too many reviews to check.")


def _authorize(repo: str, number: int, sha: str, token: str, phase: str) -> tuple[str, str]:
    """``(approver, approved commit)`` for a start in ``phase``.

    ``validate`` needs a maintainer's approving review of the head ``sha``. ``explore`` takes the
    most recent maintainer whose latest decision approves, at any commit. A maintainer whose latest
    decision requests changes blocks both.
    """
    bot = (resolve_self_login(token) or "").lower()
    if not bot:
        raise JobRefused("Cannot read the agent's own GitHub login, so approvals cannot be checked.")
    reviews = _reviews(repo, number, token)
    roles: dict[str, str] = {}

    def maintainer(login: str) -> bool:
        if login not in roles:
            path = f"/repos/{repo}/collaborators/{urllib.parse.quote(login)}/permission"
            try:
                answer = _rest_call("GET", path, token)
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                answer = {}
            roles[login] = answer.get("role_name", "") if isinstance(answer, dict) else ""
        return roles[login] in _MAINTAINER_ROLES

    # GitHub lists reviews oldest first. A comment-only review changes no one's decision. ``latest``
    # keeps each reviewer's latest decision, in the order of those decisions.
    latest: dict[str, dict[str, Any]] = {}
    for review in reviews:
        login = ((review.get("user") or {}).get("login") or "") if isinstance(review, dict) else ""
        state = review.get("state") if login else None
        if login.lower() == bot or state not in _DECISIVE_STATES:
            continue
        latest.pop(login, None)
        latest[login] = review
    for login, review in latest.items():
        if review["state"] == "CHANGES_REQUESTED" and maintainer(login):
            raise JobRefused(f"Maintainer {login} requested changes; their latest review must not block.")
    # Only a latest decision counts: a dismissal or a newer review replaces an older approval.
    for login, review in reversed(latest.items()):
        commit = review.get("commit_id")
        if (
            review["state"] == "APPROVED"
            and isinstance(commit, str)
            and _SHA.fullmatch(commit)
            and (phase == "explore" or commit == sha)
            and maintainer(login)
        ):
            return login, commit
    if phase == "validate":
        raise JobRefused(
            f"No repository admin or maintainer (other than the agent) approved head commit {sha[:7]}. "
            "Ask a maintainer to approve the study PR at this commit."
        )
    raise JobRefused(
        "No repository admin or maintainer (other than the agent) has approved this study. "
        f"The PI's approving review of the study PR approves {STUDY_CARD} and its budget."
    )


def _strict_json(text: str) -> Any:
    """JSON with no duplicate key and no NaN or Infinity, else ``ValueError``."""

    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        if len({k for k, _ in pairs}) != len(pairs):
            raise ValueError("duplicate key")
        return dict(pairs)

    def no_constant(name: str) -> Any:
        raise ValueError(name)

    return json.loads(text, object_pairs_hook=no_duplicates, parse_constant=no_constant)


def _budget(repo: str, study: str, approval: str, token: str, settings: JobSettings) -> int | float:
    """The instance-hours in the ``budget`` block of ``<study>/STUDY.md`` at the approved commit."""
    where = f"{STUDY_CARD} at the approved commit {approval[:7]}"
    path = f"/repos/{repo}/contents/{urllib.parse.quote(f'{study}/{STUDY_CARD}')}?ref={approval}"
    try:
        answer = _rest_call("GET", path, token)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        raise JobRefused(f"The study has no {where}.") from None
    if not (
        isinstance(answer, dict)
        and answer.get("type") == "file"
        and answer.get("encoding") == "base64"
        and isinstance(answer.get("size"), int)
        and answer["size"] <= _MAX_CARD_BYTES
    ):
        raise JobRefused(f"{where} must be a file of at most {_MAX_CARD_BYTES >> 10} KB.")
    text = base64.b64decode(answer.get("content") or "").decode("utf-8", "replace")
    bodies = [m[1] for m in _BUDGET_BLOCK.finditer(text)]
    if len(bodies) != 1:
        raise JobRefused(f"{where} must hold exactly one ```budget block; it holds {len(bodies)}.")
    try:
        block = _strict_json(bodies[0])
    except ValueError as e:
        raise JobRefused(f"The budget block of {where} is not strict JSON ({e}).") from None
    hours = block.get("instance_hours") if isinstance(block, dict) and set(block) == {"instance_hours"} else None
    if not (
        isinstance(hours, (int, float))
        and not isinstance(hours, bool)
        and math.isfinite(hours)
        and 0 < hours <= settings.max_study_hours
    ):
        raise JobRefused(
            f'The budget block of {where} must be {{"instance_hours": <h>}}, with h above 0 and at most '
            f"{settings.max_study_hours}."
        )
    return hours


def _download(path: str, token: str) -> bytes:
    req = urllib.request.Request(f"{GITHUB_REST_URL}{path}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "strandly-run-job/1.0")
    with open_github(req, token, timeout=60) as resp:
        data: bytes = resp.read(_MAX_ARCHIVE_BYTES + 1)
    if len(data) > _MAX_ARCHIVE_BYTES:
        raise JobRefused(f"The repository archive is larger than {_MAX_ARCHIVE_BYTES >> 20} MB.")
    return data


def _study_files(archive: bytes, study: str) -> dict[str, bytes]:
    """The study directory's files from a GitHub tarball, keyed by path inside the study."""
    prefix = f"{study}/"
    selected: list[tuple[str, tarfile.TarInfo]] = []
    study_bytes = 0
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        # Check the whole archive first; extract the study only once every check has passed.
        for count, member in enumerate(tar, 1):
            if count > _MAX_MEMBERS:
                raise JobRefused(f"The repository archive has more than {_MAX_MEMBERS} entries.")
            if member.name.startswith("/") or ".." in member.name.split("/"):
                raise JobRefused(f"The archive has an unsafe path: {member.name!r}.")
            # Where this entry ends in the unpacked stream: every header and padding byte so far.
            end = member.offset_data + -(-member.size // _TAR_BLOCK) * _TAR_BLOCK
            if end > _MAX_UNPACKED_BYTES:
                raise JobRefused("The repository archive unpacks to more than 1 GB.")
            # GitHub puts every file under one top-level "<owner>-<repo>-<sha7>/" directory.
            path = member.name.partition("/")[2]
            if not path.startswith(prefix) or member.isdir():
                continue
            name = path[len(prefix):]
            if not member.isfile():
                raise JobRefused(f"{path} is a link or special file; a study holds regular files only.")
            if name == LAUNCHER_NAME or name.startswith(f"{LAUNCHER_NAME}/"):
                raise JobRefused(f"{path} clashes with the trusted launcher; rename it.")
            study_bytes += member.size
            if study_bytes > _MAX_STUDY_BYTES:
                raise JobRefused(f"The study is larger than {_MAX_STUDY_BYTES >> 20} MB.")
            selected.append((name, member))
        files: dict[str, bytes] = {}
        for name, member in selected:
            extracted = tar.extractfile(member)
            files[name] = extracted.read() if extracted else b""
    return files


def _job_spec(files: dict[str, bytes], spec: str, settings: JobSettings, plan: str) -> dict[str, Any]:
    """The validated ``job <spec>`` block of the study's ``plan`` file (NOTEBOOK.md or VALIDATION.md)."""
    if plan not in files:
        raise JobRefused(f"The study has no {plan} at the head commit.")
    text = files[plan].decode("utf-8", "replace")
    bodies = [m[2] for m in _JOB_BLOCK.finditer(text) if m[1] == spec]
    if len(bodies) != 1:
        raise JobRefused(f"{plan} must hold exactly one ```job {spec} block; it holds {len(bodies)}.")
    try:
        job = _strict_json(bodies[0])
    except ValueError as e:
        raise JobRefused(f"The job {spec} block is not strict JSON ({e}).") from None
    if not isinstance(job, dict) or not _JOB_FIELDS <= set(job) <= _JOB_FIELDS | {"args"}:
        raise JobRefused(f"The job block takes {', '.join(sorted(_JOB_FIELDS))} and optional args, nothing else.")
    for key in ("entrypoint", "analysis"):
        path = job[key]
        if not (isinstance(path, str) and path.endswith(".py") and _REL_PATH.fullmatch(path)):
            raise JobRefused(f"{key} must be a relative .py path inside the study.")
        if path not in files:
            raise JobRefused(f"{key} {path} does not exist in the study at the head commit.")
    args = job.get("args", {})
    if not isinstance(args, dict) or not all(
        _ARG_KEY.fullmatch(k)
        and isinstance(v, (str, int, float))
        and (not isinstance(v, float) or math.isfinite(v))
        for k, v in args.items()
    ):
        raise JobRefused("args must be a flat object of strings, numbers and booleans.")
    kind, count, minutes = job["instance_type"], job["instance_count"], job["max_runtime_minutes"]
    if not isinstance(kind, str) or kind not in settings.instance_types:
        raise JobRefused(f"instance_type {kind!r} is not allowed ({', '.join(sorted(settings.instance_types))}).")
    for value, cap, label in (
        (count, settings.max_instances, "instance_count"),
        (minutes, settings.max_runtime_hours * 60, "max_runtime_minutes"),
    ):
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= cap:
            raise JobRefused(f"{label} must be a whole number from 1 to {cap}.")
    return job


def _source_archive(files: dict[str, bytes], job: dict[str, Any]) -> bytes:
    """``sourcedir.tar.gz``: the study files and the launcher, byte-identical for the same input."""
    argv = [
        part
        for key, value in sorted(job.get("args", {}).items())
        for part in (f"--{key}", value if isinstance(value, str) else json.dumps(value))
    ]
    plan = json.dumps([[job["entrypoint"], *argv], [job["analysis"]]])
    members = {**files, LAUNCHER_NAME: _LAUNCHER.replace("__PLAN__", repr(plan)).encode()}
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz, tarfile.open(fileobj=gz, mode="w") as tar:
        for name, data in sorted(members.items()):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _missing(error: Any) -> bool:
    """Whether a DescribeTrainingJob error says that the job does not exist."""
    e = error.response.get("Error", {})
    return e.get("Code") == "ResourceNotFound" or (
        e.get("Code") == "ValidationException" and "not found" in str(e.get("Message", "")).lower()
    )


def _created(entry: dict[str, Any]) -> datetime:
    return datetime.strptime(entry["created"], _TIME_FORMAT).replace(tzinfo=timezone.utc)


def _records(client: Callable[[str], Any], settings: JobSettings, repo: str, number: int) -> list[dict[str, Any]]:
    """Every ledger entry of the PR, oldest first, each with its status and counted instance-hours.

    SageMaker answers for every entry, a cancelled one included, so a job that exists always counts
    by its status: a running job its reservation, an ended job its billable time. An entry whose job
    SageMaker does not know counts 0 when it is cancelled. Otherwise it counts its reservation for
    20 minutes after its entry was written, then 0.
    """
    from botocore.exceptions import ClientError

    s3, keys, page = client("s3"), [], {"Bucket": settings.bucket, "Prefix": f"ledger/{repo}/{number}/"}
    while True:
        listing = s3.list_objects_v2(**page)
        keys += [item["Key"] for item in listing.get("Contents", [])]
        if not listing.get("IsTruncated"):
            break
        page["ContinuationToken"] = listing["NextContinuationToken"]
    now, records = _now(), []
    for key in keys:
        entry = json.loads(s3.get_object(Bucket=settings.bucket, Key=key)["Body"].read())
        reservation = entry["instance_count"] * entry["max_runtime_minutes"] / 60
        hours, reserved, output = 0.0, False, None
        try:
            d = client("sagemaker").describe_training_job(TrainingJobName=entry["job"])
        except ClientError as e:
            if not _missing(e):
                raise
            if "cancelled" in entry:
                status = "Cancelled"
            else:
                status, reserved = "NotFound", now - _created(entry) < _NOT_FOUND_GRACE
                hours = reservation if reserved else 0.0
        else:
            status, output = d["TrainingJobStatus"], (d.get("ModelArtifacts") or {}).get("S3ModelArtifacts")
            if status in _ENDED:
                seconds = d.get("BillableTimeInSeconds")
                if seconds is None:
                    seconds = d.get("TrainingTimeInSeconds") or 0
                count = (d.get("ResourceConfig") or {}).get("InstanceCount") or entry["instance_count"]
                hours = seconds * count / 3600
            else:
                hours, reserved = reservation, True
        records.append({"entry": entry, "status": status, "hours": hours, "reserved": reserved, "output": output})
    return sorted(records, key=lambda r: (r["entry"]["created"], r["entry"]["job"]))


def _usage(records: list[dict[str, Any]], study: str) -> tuple[float, float]:
    """The study's instance-hours ``(used by ended jobs, reserved by running and new jobs)``."""
    mine = [r for r in records if r["entry"]["study"] == study]
    return sum(r["hours"] for r in mine if not r["reserved"]), sum(r["hours"] for r in mine if r["reserved"])


def _budget_view(budget: int | float, used: float, reserved: float) -> dict[str, Any]:
    return {
        "instance_hours": budget,
        "used": round(used, 3),
        "reserved": round(reserved, 3),
        "left": round(budget - used - reserved, 3),
    }


def start_job(
    gh: GitHubSettings,
    settings: JobSettings,
    client: Callable[[str], Any],
    *,
    pr_url: str,
    study: str,
    spec: str,
    phase: str,
) -> dict[str, Any]:
    """Check the approval, the budget and the spec, record the job, upload the code, create the job."""
    from botocore.exceptions import ClientError

    phase = phase.strip().lower()
    if phase not in PLAN_FILES:
        raise JobRefused("phase must be explore or validate.")
    if not spec:
        raise JobRefused(f"spec is required: the name of a ```job block in {' or '.join(PLAN_FILES.values())}.")
    pr_path, allowed, study = _target(gh, pr_url, study, study_required=True)
    if not _SPEC.fullmatch(spec):
        raise JobRefused("spec must be 1-16 characters of a-z, 0-9 and '-'.")
    token = _get_token(gh, False)
    if not token:
        raise JobRefused("No GitHub token is configured.")

    repo, number, sha = _read_pr(pr_path, allowed, token)
    name = f"{settings.tag}-{sha[:7]}-{spec}"
    if not _JOB_NAME.fullmatch(name):
        raise JobRefused(f"spec {spec!r} does not make a valid SageMaker job name.")
    approver, approval = _authorize(repo, number, sha, token, phase)
    budget = _budget(repo, study, approval, token, settings)
    files = _study_files(_download(f"/repos/{repo}/tarball/{sha}", token), study)
    job = _job_spec(files, spec, settings, PLAN_FILES[phase])
    reservation = job["instance_count"] * job["max_runtime_minutes"] / 60
    records = _records(client, settings, repo, number)
    if len(records) >= _MAX_LEDGER_ENTRIES:
        raise JobRefused(f"{repo}#{number} has {len(records)} ledger entries, the most a PR can have. No more jobs can start.")
    used, reserved = _usage(records, study)
    if used + reserved + reservation > budget + _EPSILON:
        view = _budget_view(budget, used, reserved)
        raise JobRefused(
            f"The job reserves {round(reservation, 3):g} instance-hours. The study has used {view['used']:g} and "
            f"reserved {view['reserved']:g} of its {budget:g} instance-hours, so {view['left']:g} are left. "
            f"Ask the PI to raise the budget in {STUDY_CARD} and approve that commit."
        )
    body = _source_archive(files, job)
    code_key = f"code/{name}/sourcedir.tar.gz"
    code_uri = f"s3://{settings.bucket}/{code_key}"
    # The PR or its reviews may have changed during the reads above: check both again before
    # the first write. The PR is read last, so a push during the review reads is caught too.
    again = _authorize(repo, number, sha, token, phase), _read_pr(pr_path, allowed, token)
    if again != ((approver, approval), (repo, number, sha)):
        raise JobRefused(f"{repo}#{number} changed while the job was prepared; start it again.")
    entry = {
        "job": name, "repo": repo, "pr": number, "sha": sha, "study": study, "spec": spec, "phase": phase,
        "approver": approver, "approval": approval, "args": job.get("args", {}),
        "instance_type": job["instance_type"], "instance_count": job["instance_count"],
        "max_runtime_minutes": job["max_runtime_minutes"], "created": _now().strftime(_TIME_FORMAT),
    }
    deadline = _created(entry) + _CREATE_DEADLINE
    s3, ledger_key = client("s3"), f"ledger/{repo}/{number}/{name}.json"
    # The ledger entry comes first, and only once: S3 refuses the write when the key exists.
    s3.put_object(Bucket=settings.bucket, Key=ledger_key, Body=json.dumps(entry).encode(), IfNoneMatch="*")
    try:
        # Write, then check: a start that wrote its entry at the same time is counted now.
        records = _records(client, settings, repo, number)
        if len(records) > _MAX_LEDGER_ENTRIES:
            raise JobRefused(f"{repo}#{number} has more than {_MAX_LEDGER_ENTRIES} ledger entries. No more jobs can start.")
        used, reserved = _usage(records, study)
        if used + reserved > budget + _EPSILON:
            raise JobRefused("Another start took the rest of the budget; start again.")
        # The code a job ran is never replaced.
        s3.put_object(Bucket=settings.bucket, Key=code_key, Body=body, IfNoneMatch="*")
        sagemaker = client("sagemaker")
        # Script mode, as the SageMaker Python SDK sends it: every hyperparameter value JSON-encoded.
        hyperparameters = {
            "sagemaker_program": LAUNCHER_NAME,
            "sagemaker_submit_directory": code_uri,
            "sagemaker_container_log_level": logging.INFO,
            "sagemaker_job_name": name,
            "sagemaker_region": sagemaker.meta.region_name,
        }
        tags = (settings.tag, repo, str(number), sha, study, spec, phase, approver, approval)
        # Past the deadline, a count may soon release this entry's hours: never create the job then.
        if _now() > deadline:
            raise JobRefused(
                f"More than {_CREATE_DEADLINE.seconds // 60} minutes passed after the ledger entry was written, "
                "so the job was not created."
            )
        sagemaker.create_training_job(
            TrainingJobName=name,
            AlgorithmSpecification={"TrainingImage": settings.image, "TrainingInputMode": "File"},
            RoleArn=settings.role_arn,
            HyperParameters={k: json.dumps(v) for k, v in hyperparameters.items()},
            OutputDataConfig={"S3OutputPath": f"s3://{settings.bucket}/jobs/"},
            ResourceConfig={
                "InstanceType": job["instance_type"],
                "InstanceCount": job["instance_count"],
                "VolumeSizeInGB": _VOLUME_GB,
            },
            StoppingCondition={"MaxRuntimeInSeconds": job["max_runtime_minutes"] * 60},
            Tags=[{"Key": k, "Value": v} for k, v in zip(JOB_TAG_KEYS, tags, strict=True)],
        )
    except (JobRefused, ClientError) as e:
        error = {} if isinstance(e, JobRefused) else e.response.get("Error", {})
        code = error.get("Code")
        if code == "ResourceInUse":
            # A retried request whose first attempt created the job gets this answer. The entry stays,
            # and every count finds the job by its status.
            raise JobRefused(
                f"SageMaker already has the job {name}. A retried request may have created it, so its ledger "
                f"entry stays. Call run_job status for {name} before you start anything else."
            ) from None
        # A cancelled entry counts 0 only while SageMaker does not know its job.
        reason = str(e) if code is None else f"AWS refused the call ({code})"
        try:
            cancelled = json.dumps({**entry, "cancelled": reason}).encode()
            s3.put_object(Bucket=settings.bucket, Key=ledger_key, Body=cancelled)
        except Exception:  # noqa: BLE001 - an entry whose job does not exist counts 0 after 20 minutes
            logger.warning("run_job could not cancel the ledger entry %s", ledger_key, exc_info=True)
        if code == "PreconditionFailed":
            raise JobRefused("That job already exists: each (commit, spec) pair runs once.") from None
        refusal = str(e) if code is None else f"AWS refused the call ({code}): {error.get('Message')}"
        raise JobRefused(f"{refusal} {_CANCELLED}") from None
    logger.info("run_job started %s (%s#%d at %s, %s, approved by %s)", name, repo, number, sha, phase, approver)
    return {
        "job": name,
        "sha": sha,
        "phase": phase,
        "spec": spec,
        "approver": approver,
        "approval": approval,
        "instance": f"{job['instance_count']} x {job['instance_type']}",
        "max_runtime_minutes": job["max_runtime_minutes"],
        "code": code_uri,
        "output": f"s3://{settings.bucket}/jobs/{name}/output/model.tar.gz",
        "budget": _budget_view(budget, used, reserved),
        "next": f"Arm a check job on `await job_status({name!r})` to wake this conversation when "
        "the job ends; do not poll. run_job list gives the record of every job of this PR.",
    }


def list_jobs(
    gh: GitHubSettings, settings: JobSettings, client: Callable[[str], Any], *, pr_url: str, study: str
) -> dict[str, Any]:
    """Every ledger entry of the PR, and the study's budget when ``study`` is given. It writes nothing."""
    pr_path, allowed, study = _target(gh, pr_url, study, study_required=False)
    token = _get_token(gh, False)
    if not token:
        raise JobRefused("No GitHub token is configured.")
    repo, number, sha = _read_pr(pr_path, allowed, token, open_only=False)
    records = _records(client, settings, repo, number)
    jobs = [
        {
            "job": e["job"], "phase": e["phase"], "sha": e["sha"], "spec": e["spec"], "args": e["args"],
            "instance": f"{e['instance_count']} x {e['instance_type']}",
            "max_runtime_minutes": e["max_runtime_minutes"], "created": e["created"], "status": r["status"],
            "hours": round(r["hours"], 3), "output": r["output"],
        }
        for r in records
        for e in [r["entry"]]
    ]
    out: dict[str, Any] = {"pr": f"{repo}#{number}", "jobs": jobs}
    if study:
        try:
            approver, approval = _authorize(repo, number, sha, token, "explore")
            budget = _budget(repo, study, approval, token, settings)
            out["budget"] = {**_budget_view(budget, *_usage(records, study)), "approval": approval, "approver": approver}
        except JobRefused as e:
            out["budget"], out["budget_reason"] = None, str(e)
    return out


def _own_job(settings: JobSettings, job: str) -> str:
    name = (job or "").strip()
    if not (name.startswith(f"{settings.tag}-") and _JOB_NAME.fullmatch(name)):
        raise JobRefused(f"Only this deployment's jobs ({settings.tag}-*) can be read or stopped.")
    return name


def _result(status: str, text: str) -> dict[str, Any]:
    return {"status": status, "content": [{"text": text}]}


def make_run_job(gh: GitHubSettings, settings: JobSettings, client: Callable[[str], Any]) -> Any:
    """Return the tool; ``client(service)`` yields a boto3 client (``s3``, ``sagemaker``)."""
    from botocore.exceptions import ClientError
    from strands import tool

    @tool(name=RUN_JOB_TOOL_NAME)
    def run_job(
        action: str, pr_url: str = "", study: str = "", spec: str = "", job: str = "", phase: str = "explore"
    ) -> dict[str, Any]:
        """Start, check, stop or list a study's SageMaker training jobs. Every job counts against the study's budget.

        ``start`` runs the ``job <spec>`` block of a plan file at the PR's head commit: ``NOTEBOOK.md``
        for phase ``explore``, ``VALIDATION.md`` for phase ``validate``. For explore, a repository
        admin or maintainer must have approved the study PR at any commit. For validate, they must have
        approved the head commit. A maintainer's latest review that requests changes blocks every
        start. The ``budget`` block of ``STUDY.md`` at the approved commit caps the study's
        instance-hours, and start refuses a job that does not fit. Push the plan and its job blocks
        first, because the job runs the head commit. Each (commit, spec) pair runs once. After a
        start, arm a check job to wait for the end. Do not poll.

        ``status`` and ``stop`` take the job name that start returned. ``list`` changes nothing. It
        gives every job of the PR, oldest first, with its status and instance-hours. With ``study``,
        it also gives the study's budget: used, reserved and left.

        Args:
            action: start | status | stop | list.
            pr_url: For start and list: the study PR, https://github.com/<owner>/<repo>/pull/<number>.
            study: For start: the study directory in the repository, such as studies/<slug>. For
                list: optional, adds the budget.
            spec: For start: the name of a job block in the plan file, such as t1.
            job: For status and stop: the job name that start returned.
            phase: For start: explore (a test in NOTEBOOK.md, the default) or validate (a job in
                VALIDATION.md).
        """
        verb = (action or "").strip().lower()
        try:
            if verb == "start":
                out = start_job(gh, settings, client, pr_url=pr_url, study=study, spec=spec, phase=phase)
            elif verb == "list":
                out = list_jobs(gh, settings, client, pr_url=pr_url, study=study)
            elif verb == "status":
                name = _own_job(settings, job)
                d = client("sagemaker").describe_training_job(TrainingJobName=name)
                end = d.get("TrainingEndTime")
                out = {
                    "job": name,
                    "status": d.get("TrainingJobStatus"),
                    "secondary_status": d.get("SecondaryStatus"),
                    "failure_reason": d.get("FailureReason"),
                    "end_time": end.isoformat() if end else None,
                    "output": (d.get("ModelArtifacts") or {}).get("S3ModelArtifacts"),
                }
            elif verb == "stop":
                name = _own_job(settings, job)
                client("sagemaker").stop_training_job(TrainingJobName=name)
                out = {"job": name, "stopping": True}
            else:
                raise JobRefused("action must be start, status, stop or list.")
        except JobRefused as e:
            return _result("error", str(e))
        except urllib.error.HTTPError as e:
            return _result("error", f"GitHub answered HTTP {e.code}; nothing was started.")
        except ClientError as e:
            error = e.response.get("Error", {})
            if error.get("Code") == "PreconditionFailed":
                return _result("error", "That job already exists: each (commit, spec) pair runs once.")
            return _result("error", f"AWS refused the call ({error.get('Code')}): {error.get('Message')}")
        except Exception as e:  # noqa: BLE001 - a malformed answer is reported, never raised
            logger.warning("run_job %s failed", verb, exc_info=True)
            return _result("error", f"run_job {verb} failed ({type(e).__name__}); check status first.")
        return _result("success", json.dumps(out))

    return run_job
