"""Summarize one exploration job: write the observed coverage to ``$SM_MODEL_DIR/summary.json``.

Standard library only. Reads ``runs/config.json`` and ``runs/replications.jsonl``. The summary
applies no decision rule: a test's plan in NOTEBOOK.md says what result would change the next step.
"""

import json
import math
import os
from pathlib import Path
from statistics import NormalDist

Z = NormalDist().inv_cdf(0.975)


def wilson(successes: int, trials: int, z: float = Z) -> tuple[float, float]:
    """The Wilson score interval for a binomial proportion (Wilson 1927)."""
    p = successes / trials
    denominator = 1 + z * z / trials
    centre = (p + z * z / (2 * trials)) / denominator
    half = z * math.sqrt(p * (1 - p) / trials + z * z / (4 * trials * trials)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


def main() -> None:
    model = Path(os.environ["SM_MODEL_DIR"])
    config = json.loads((model / "runs" / "config.json").read_text())
    lines = (model / "runs" / "replications.jsonl").read_text().splitlines()
    rows = [json.loads(line) for line in lines]
    if len(rows) != config["replications"]:
        raise SystemExit(f"expected {config['replications']} replications, found {len(rows)}")
    covered = sum(row["covered"] for row in rows)
    summary = {
        "coverage": covered / len(rows),
        "wilson_95": list(wilson(covered, len(rows))),
        "covered": covered,
        "replications": len(rows),
        "n": config["n"],
        "bootstrap": config["bootstrap"],
        "seed": config["seed"],
    }
    (model / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
