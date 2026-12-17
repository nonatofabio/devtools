"""Simulate 95% percentile bootstrap intervals for the mean of Exponential(1) samples of size ``--n``.

Writes ``runs/config.json`` and one JSON line per replication to ``runs/replications.jsonl`` under
``$SM_MODEL_DIR``. Standard library only. The data is generated here from ``--seed``.
"""

import argparse
import json
import math
import os
import platform
import random
from pathlib import Path

TRUE_MEAN = 1.0


def percentile_interval(values: list[float]) -> tuple[float, float]:
    """The 95% percentile interval: the B/40-th and (B - B/40)-th of the B ordered values."""
    b = len(values)
    if b < 40 or b % 40:
        raise ValueError("the number of bootstrap resamples must be a positive multiple of 40")
    ordered = sorted(values)
    k = b // 40
    return ordered[k - 1], ordered[b - k - 1]


def bootstrap_means(sample: list[float], b: int, rng: random.Random) -> list[float]:
    """The means of ``b`` resamples of ``sample``, each drawn with replacement at full size."""
    # fsum is correctly rounded, so the means do not depend on summation order. The random
    # module's algorithms may still change across Python versions.
    n = len(sample)
    return [math.fsum(rng.choices(sample, k=n)) / n for _ in range(b)]


def replicate(rng: random.Random, b: int, n: int) -> dict:
    """One replication: draw a sample, bootstrap it, and check whether the interval covers 1."""
    sample = [rng.expovariate(1.0) for _ in range(n)]
    lower, upper = percentile_interval(bootstrap_means(sample, b, rng))
    return {
        "mean": math.fsum(sample) / n,
        "lower": lower,
        "upper": upper,
        "covered": lower <= TRUE_MEAN <= upper,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--replications", type=int, required=True)
    parser.add_argument("--bootstrap", type=int, required=True)
    parser.add_argument("--n", type=int, default=30, help="the sample size (default 30)")
    args = parser.parse_args()
    if args.n < 1:
        parser.error("--n must be at least 1")

    runs = Path(os.environ["SM_MODEL_DIR"]) / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    config = {**vars(args), "true_mean": TRUE_MEAN, "python": platform.python_version()}
    (runs / "config.json").write_text(json.dumps(config, indent=2) + "\n")
    rng = random.Random(args.seed)
    with open(runs / "replications.jsonl", "w") as out:
        for rep in range(args.replications):
            out.write(json.dumps({"rep": rep, **replicate(rng, args.bootstrap, args.n)}) + "\n")


if __name__ == "__main__":
    main()
