"""The example lab program: its NOTEBOOK.md and VALIDATION.md job blocks pass ``run_job``'s own
checks, its study code writes a valid ``summary.json`` and ``verdicts.json``, and its statistics
match published values and the numbers its files state."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import math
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
VALIDATION = "validation/bootstrap-coverage"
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


def _load(directory: str, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        f"lab_program_{name}", PROGRAM / directory / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _study_files(*, validated: bool = False) -> dict[str, bytes]:
    """The study as ``run_job`` extracts it from a GitHub tarball of the program repository. With
    ``validated``, the study also holds the reference validation files, as after the PI asks for them."""
    paths = {path: path.relative_to(PROGRAM) for path in (PROGRAM / STUDY).iterdir()}
    paths |= {p: Path(STUDY) / p.name for p in (PROGRAM / VALIDATION).iterdir() if validated}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in sorted(p for p in PROGRAM.glob("*.md")):
            tar.add(path, arcname=f"example-org-lab-program-abc1234/{path.name}")
        for path, name in sorted(paths.items()):
            if path.is_file():
                tar.add(path, arcname=f"example-org-lab-program-abc1234/{name}")
    return rj._study_files(buf.getvalue(), STUDY)


def _blocks(plan: str) -> dict[str, dict]:
    text = _study_files(validated=True)[plan].decode()
    return {m[1]: json.loads(m[2]) for m in rj._JOB_BLOCK.finditer(text)}


def _run(code: Path, model: Path, *argv: str) -> None:
    subprocess.run(
        [sys.executable, *argv],
        cwd=code,
        env={**os.environ, "SM_MODEL_DIR": str(model)},
        check=True,
    )


def _launch(tmp_path: Path, files: dict[str, bytes], job: dict, **args: int) -> tuple[Path, Path]:
    """Run the trusted launcher of ``run_job``'s code archive with smaller ``args``."""
    tiny = {**job, "args": {**job["args"], **args}}
    code, model = tmp_path / "code", tmp_path / "model"
    with tarfile.open(fileobj=io.BytesIO(rj._source_archive(files, tiny)), mode="r:gz") as tar:
        tar.extractall(code, filter="data")
    _run(code, model, rj.LAUNCHER_NAME)
    return code, model


@pytest.mark.parametrize("spec", ["t1-s1", "t1-s2"])
def test_notebook_job_specs_pass_run_job_validation(spec: str) -> None:
    assert SETTINGS is not None and "ml.m5.large" in SETTINGS.instance_types
    files = _study_files()
    assert set(files) == {"STUDY.md", "NOTEBOOK.md", "run.py", "summarize.py"}
    assert rj.PLAN_FILES == {"explore": "NOTEBOOK.md", "validate": "VALIDATION.md"}
    job = rj._job_spec(files, spec, SETTINGS, "NOTEBOOK.md")
    assert (job["analysis"], job["args"]["seed"], job["args"]["n"]) == (
        "summarize.py",
        int(spec[-1]),
        30,
    )
    assert rj._JOB_NAME.fullmatch(f"{SETTINGS.tag}-abc1234-{spec}")


@pytest.mark.parametrize("spec", ["validate", "validate-2"])
def test_validation_job_specs_pass_run_job_validation(spec: str) -> None:
    assert SETTINGS is not None
    files = _study_files(validated=True)
    assert set(files) == {
        "STUDY.md",
        "NOTEBOOK.md",
        "VALIDATION.md",
        "run.py",
        "summarize.py",
        "analyze.py",
    }
    job = rj._job_spec(files, spec, SETTINGS, "VALIDATION.md")
    assert (job["analysis"], job["args"]["replications"]) == ("analyze.py", 20_000)


def test_t1_reserves_at_most_a_quarter_of_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """``run_job`` reads the budget from STUDY.md at the approved commit, here served by a stub."""
    card = (PROGRAM / STUDY / "STUDY.md").read_bytes()
    stored = {"type": "file", "encoding": "base64", "size": len(card)}
    monkeypatch.setattr(
        rj, "_rest_call", lambda *_: {**stored, "content": base64.b64encode(card).decode()}
    )
    budget = {
        "instance_hours": rj._budget("example-org/lab-program", STUDY, "a" * 40, "token", SETTINGS)
    }
    assert budget["instance_hours"] == 2
    blocks = _blocks("NOTEBOOK.md")
    assert list(blocks) == ["t1-s1", "t1-s2"]
    reserved = sum(
        job["instance_count"] * job["max_runtime_minutes"] / 60 for job in blocks.values()
    )
    assert reserved == 0.5 <= budget["instance_hours"] / 4
    validation = sum(
        job["instance_count"] * job["max_runtime_minutes"] / 60
        for job in _blocks("VALIDATION.md").values()
    )
    assert reserved + validation <= budget["instance_hours"]


def test_the_untouched_seeds_appear_in_no_notebook_block() -> None:
    """VALIDATION.md declares its untouched input on one line, and no exploration job uses it."""
    text = (PROGRAM / VALIDATION / "VALIDATION.md").read_text()
    section = text.split("## The untouched test\n", 1)[1].split("\n## ", 1)[0]
    (declared,) = re.findall(r"^Untouched: (\S+) = (.+)$", section, re.M)
    arg, values = declared[0], [int(v) for v in declared[1].split(", ")]
    assert (arg, values) == ("seed", [101, 102])
    explored = [job["args"][arg] for job in _blocks("NOTEBOOK.md").values()]
    assert explored == [1, 2] and not set(explored) & set(values)
    assert [job["args"][arg] for job in _blocks("VALIDATION.md").values()] == values
    # The untouched test keeps the explored design apart from its seeds and replications.
    t1, validate = _blocks("NOTEBOOK.md")["t1-s1"], _blocks("VALIDATION.md")["validate"]
    assert (t1["args"]["n"], t1["args"]["bootstrap"]) == (
        validate["args"]["n"],
        validate["args"]["bootstrap"],
    )


def test_the_launcher_explores_at_a_tiny_scale(tmp_path: Path) -> None:
    files = _study_files()
    code, model = _launch(
        tmp_path,
        files,
        rj._job_spec(files, "t1-s1", SETTINGS, "NOTEBOOK.md"),
        replications=25,
        bootstrap=40,
    )

    config = json.loads((model / "runs" / "config.json").read_text())
    assert (config["seed"], config["replications"], config["bootstrap"], config["n"]) == (
        1,
        25,
        40,
        30,
    )
    raw = (model / "runs" / "replications.jsonl").read_bytes()
    # A seed fixes the run files on one interpreter. Another seed gives other files.
    for seed, same in ((1, True), (2, False)):
        again = tmp_path / f"again-{seed}"
        _run(
            code, again, "run.py", "--seed", str(seed), "--replications", "25", "--bootstrap", "40"
        )
        assert ((again / "runs" / "replications.jsonl").read_bytes() == raw) is same
    rows = [json.loads(line) for line in raw.splitlines()]
    assert [row["rep"] for row in rows] == list(range(25))
    assert all(row["lower"] <= row["mean"] <= row["upper"] for row in rows)
    summary = json.loads((model / "summary.json").read_text())
    covered = sum(row["covered"] for row in rows)
    assert summary == {
        "coverage": covered / 25,
        "wilson_95": list(_load(STUDY, "summarize").wilson(covered, 25)),
        "covered": covered,
        "replications": 25,
        "n": 30,
        "bootstrap": 40,
        "seed": 1,
    }
    assert not (model / "verdicts.json").exists()


def test_the_launcher_validates_at_a_tiny_scale(tmp_path: Path) -> None:
    files = _study_files(validated=True)
    _, model = _launch(
        tmp_path,
        files,
        rj._job_spec(files, "validate", SETTINGS, "VALIDATION.md"),
        replications=25,
        bootstrap=40,
    )
    config = json.loads((model / "runs" / "config.json").read_text())
    assert (config["seed"], config["replications"], config["n"]) == (101, 25, 30)
    rows = [
        json.loads(line)
        for line in (model / "runs" / "replications.jsonl").read_text().splitlines()
    ]
    h1 = json.loads((model / "verdicts.json").read_text())["hypotheses"]["H1"]
    assert set(h1) == {"verdict", "estimate", "interval", "rule"}
    assert h1["verdict"] in ("supported", "not supported", "inconclusive")
    assert h1["estimate"] == sum(row["covered"] for row in rows) / 25
    low, high = h1["interval"]
    assert 0 <= low <= h1["estimate"] <= high <= 1
    assert not (model / "summary.json").exists()


def test_n_sets_the_sample_size(tmp_path: Path) -> None:
    """At n = 1 every resample repeats the one value, so the interval is that value."""
    code = PROGRAM / STUDY
    _run(
        code,
        tmp_path / "n1",
        "run.py",
        "--seed",
        "3",
        "--replications",
        "5",
        "--bootstrap",
        "40",
        "--n",
        "1",
    )
    assert json.loads((tmp_path / "n1" / "runs" / "config.json").read_text())["n"] == 1
    rows = [
        json.loads(line)
        for line in (tmp_path / "n1" / "runs" / "replications.jsonl").read_text().splitlines()
    ]
    assert all(row["lower"] == row["mean"] == row["upper"] for row in rows)
    _run(
        code, tmp_path / "n30", "run.py", "--seed", "3", "--replications", "5", "--bootstrap", "40"
    )
    rows = [
        json.loads(line)
        for line in (tmp_path / "n30" / "runs" / "replications.jsonl").read_text().splitlines()
    ]
    assert all(row["lower"] < row["upper"] for row in rows)
    failed = subprocess.run(
        [
            sys.executable,
            "run.py",
            "--seed",
            "3",
            "--replications",
            "5",
            "--bootstrap",
            "40",
            "--n",
            "0",
        ],
        cwd=code,
        env={**os.environ, "SM_MODEL_DIR": str(tmp_path / "n0")},
        capture_output=True,
    )
    assert failed.returncode == 2 and not (tmp_path / "n0").exists()


@pytest.mark.parametrize("module", [(STUDY, "summarize"), (VALIDATION, "analyze")])
@pytest.mark.parametrize(
    ("successes", "trials", "expected"),
    # Newcombe (1998), Statistics in Medicine 17:857-872, Table I, method 3 (Wilson score).
    [
        (81, 263, (0.2553, 0.3662)),
        (15, 148, (0.0624, 0.1605)),
        (0, 20, (0.0, 0.1611)),
        (1, 29, (0.0061, 0.1718)),
    ],
)
def test_wilson_matches_published_values(
    module: tuple[str, str], successes: int, trials: int, expected: tuple[float, float]
) -> None:
    assert tuple(round(x, 4) for x in _load(*module).wilson(successes, trials)) == expected


def _validation_text() -> str:
    return re.sub(r"\n\s+", " ", (PROGRAM / VALIDATION / "VALIDATION.md").read_text())


def test_decision_rule_and_the_validation_thresholds() -> None:
    analyze = _load(VALIDATION, "analyze")
    assert analyze.verdict(0.90, 0.9499) == "supported"
    assert analyze.verdict(0.95, 0.96) == "not supported"
    assert analyze.verdict(0.94, 0.96) == "inconclusive"
    # The thresholds VALIDATION.md states for R = 20,000 are the ones the code computes.
    found = re.search(
        r"R = 20,000 this means: `supported` if k <= ([\d,]+), `not supported` if k >= ([\d,]+)",
        _validation_text(),
    )
    assert found, "VALIDATION.md must state the count thresholds"
    most, least = (int(g.replace(",", "")) for g in found.groups())
    verdicts = [
        analyze.verdict(*analyze.wilson(k, 20_000)) for k in (most, most + 1, least - 1, least)
    ]
    assert verdicts == ["supported", "inconclusive", "inconclusive", "not supported"]


def _binomial_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p), summed exactly in log space."""
    logs = [
        math.lgamma(n + 1)
        - math.lgamma(i + 1)
        - math.lgamma(n - i + 1)
        + i * math.log(p)
        + (n - i) * math.log1p(-p)
        for i in range(k + 1)
    ]
    top = max(logs)
    return math.exp(top) * math.fsum(math.exp(x - top) for x in logs)


def test_the_stated_chance_of_supported() -> None:
    text = _validation_text()
    most = int(re.search(r"`supported` if k <= ([\d,]+)", text)[1].replace(",", ""))
    claims = re.findall(
        r"If the true coverage is ([\d.]+), one job returns `supported` with probability ([\d.]+), "
        r"and both jobs do with probability ([\d.]+)\.",
        text,
    )
    assert [c[0] for c in claims] == ["0.943", "0.95"]
    for coverage, one, both in claims:
        p = _binomial_cdf(most, 20_000, float(coverage))
        for stated, exact in ((one, p), (both, p * p)):
            assert round(exact, len(stated) - 2) == float(stated), (coverage, stated, exact)


def test_percentile_interval_takes_the_stated_order_statistics() -> None:
    run = _load(STUDY, "run")
    values = list(range(1, 2001))
    random.Random(0).shuffle(values)
    assert run.percentile_interval(values) == (50, 1950)
    assert "50th to the 1,950th ordered resample mean" in re.sub(
        r"\s+", " ", (PROGRAM / STUDY / "STUDY.md").read_text()
    )
    with pytest.raises(ValueError):
        run.percentile_interval(list(range(100)))


def test_bootstrap_of_a_two_point_sample_follows_the_binomial() -> None:
    """Resample means of fifteen 0s and fifteen 1s are Binomial(30, 1/2) / 30, whose 2.5% and 97.5%
    quantiles are 10/30 and 20/30. At 40,000 resamples both order statistics are 5 SDs clear."""
    run = _load(STUDY, "run")
    means = run.bootstrap_means([0.0] * 15 + [1.0] * 15, 40_000, random.Random(7))
    assert abs(sum(means) / len(means) - 0.5) < 0.002  # 4.4 standard errors
    assert run.percentile_interval(means) == (10 / 30, 20 / 30)
