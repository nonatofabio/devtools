"""The example lab program: its PREREG passes ``run_job``'s own checks, and its study code writes a
valid ``verdicts.json`` with statistics that match published values."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import random
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from types import ModuleType

import pytest

from strandly.core.config import Config
from strandly.tools import run_job as rj

PROGRAM = Path(__file__).resolve().parents[2] / "examples" / "lab-program"
STUDY = "studies/bootstrap-coverage"
SETTINGS = rj.job_settings(
    Config(
        values={
            "STRANDLY_JOB_ROLE_ARN": "arn:aws:iam::111111111111:role/lab-dev-research-job",
            "STRANDLY_JOB_BUCKET": "lab-dev-research-111111111111",
            "STRANDLY_JOB_IMAGE": "111111111111.dkr.ecr.us-west-2.amazonaws.com/example-training:1",
            "STRANDLY_TEST_MANAGED_BY_VALUE": "example-lab-preview",
        }
    )
)


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"lab_program_{name}", PROGRAM / STUDY / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _study_files() -> dict[str, bytes]:
    """The study as ``run_job`` extracts it from a GitHub tarball of the program repository."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in sorted(p for p in PROGRAM.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            tar.add(path, arcname=f"example-org-lab-program-abc1234/{path.relative_to(PROGRAM)}")
    return rj._study_files(buf.getvalue(), STUDY)


@pytest.mark.parametrize("spec", ["primary", "replication"])
def test_prereg_job_specs_pass_run_job_validation(spec: str) -> None:
    assert SETTINGS is not None and "ml.m5.large" in SETTINGS.instance_types
    files = _study_files()
    assert set(files) == {"PREREG.md", "run.py", "analyze.py"}
    job = rj._job_spec(files, spec, SETTINGS, "PREREG.md")
    assert job["args"]["seed"] == {"primary": 1, "replication": 2}[spec]
    assert rj._JOB_NAME.fullmatch(f"{SETTINGS.tag}-abc1234-{spec}")


def test_prereg_holds_exactly_the_two_specs() -> None:
    text = (PROGRAM / STUDY / "PREREG.md").read_text()
    assert [m[1] for m in rj._JOB_BLOCK.finditer(text)] == ["primary", "replication"]


def test_the_launcher_runs_the_study_at_a_tiny_scale(tmp_path: Path) -> None:
    files = _study_files()
    job = rj._job_spec(files, "primary", SETTINGS, "PREREG.md")
    tiny = {**job, "args": {**job["args"], "replications": 25, "bootstrap": 40}}
    code, model = tmp_path / "code", tmp_path / "model"
    with tarfile.open(fileobj=io.BytesIO(rj._source_archive(files, tiny)), mode="r:gz") as tar:
        tar.extractall(code, filter="data")
    env = {**os.environ, "SM_MODEL_DIR": str(model)}
    subprocess.run([sys.executable, rj.LAUNCHER_NAME], cwd=code, env=env, check=True)

    config = json.loads((model / "runs" / "config.json").read_text())
    assert (config["seed"], config["replications"], config["bootstrap"], config["n"]) == (1, 25, 40, 30)
    raw = (model / "runs" / "replications.jsonl").read_bytes()
    # A seed fixes the run files on one interpreter; another seed gives other files.
    for seed, same in ((1, True), (2, False)):
        again = tmp_path / f"again-{seed}"
        argv = ["--seed", str(seed), "--replications", "25", "--bootstrap", "40"]
        subprocess.run([sys.executable, "run.py", *argv], cwd=code, env={**env, "SM_MODEL_DIR": str(again)}, check=True)
        assert ((again / "runs" / "replications.jsonl").read_bytes() == raw) is same
    rows = [json.loads(line) for line in raw.splitlines()]
    assert [row["rep"] for row in rows] == list(range(25))
    assert all(row["lower"] <= row["mean"] <= row["upper"] for row in rows)
    h1 = json.loads((model / "verdicts.json").read_text())["hypotheses"]["H1"]
    assert set(h1) == {"verdict", "estimate", "interval", "rule"}
    assert h1["verdict"] in ("supported", "not supported", "inconclusive")
    assert h1["estimate"] == sum(row["covered"] for row in rows) / 25
    low, high = h1["interval"]
    assert 0 <= low <= h1["estimate"] <= high <= 1


@pytest.mark.parametrize(
    ("successes", "trials", "expected"),
    # Newcombe (1998), Statistics in Medicine 17:857-872, Table I, method 3 (Wilson score).
    [(81, 263, (0.2553, 0.3662)), (15, 148, (0.0624, 0.1605)), (0, 20, (0.0, 0.1611)), (1, 29, (0.0061, 0.1718))],
)
def test_wilson_matches_published_values(successes: int, trials: int, expected: tuple[float, float]) -> None:
    assert tuple(round(x, 4) for x in _load("analyze").wilson(successes, trials)) == expected


def test_decision_rule_and_the_prereg_thresholds() -> None:
    analyze = _load("analyze")
    assert analyze.verdict(0.90, 0.9499) == "supported"
    assert analyze.verdict(0.95, 0.96) == "not supported"
    assert analyze.verdict(0.94, 0.96) == "inconclusive"
    # The thresholds PREREG.md states for R = 10,000 are the ones the code computes.
    text = (PROGRAM / STUDY / "PREREG.md").read_text().replace("\n  ", " ")
    found = re.search(r"`supported` if k <= ([\d,]+), `not supported` if k >= ([\d,]+)", text)
    assert found, "PREREG.md must state the count thresholds"
    most, least = (int(g.replace(",", "")) for g in found.groups())
    verdicts = [analyze.verdict(*analyze.wilson(k, 10_000)) for k in (most, most + 1, least - 1, least)]
    assert verdicts == ["supported", "inconclusive", "inconclusive", "not supported"]


def test_percentile_interval_takes_the_prereg_order_statistics() -> None:
    run = _load("run")
    values = list(range(1, 2001))
    random.Random(0).shuffle(values)
    assert run.percentile_interval(values) == (50, 1950)
    with pytest.raises(ValueError):
        run.percentile_interval(list(range(100)))


def test_bootstrap_of_a_two_point_sample_follows_the_binomial() -> None:
    """Resample means of fifteen 0s and fifteen 1s are Binomial(30, 1/2) / 30, whose 2.5% and 97.5%
    quantiles are 10/30 and 20/30. At 40,000 resamples both order statistics are 5 SDs clear."""
    run = _load("run")
    means = run.bootstrap_means([0.0] * 15 + [1.0] * 15, 40_000, random.Random(7))
    assert abs(sum(means) / len(means) - 0.5) < 0.002  # 4.4 standard errors
    assert run.percentile_interval(means) == (10 / 30, 20 / 30)
