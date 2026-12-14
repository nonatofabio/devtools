"""Apply the frozen H1 rule of PREREG.md to the run files and write ``$SM_MODEL_DIR/verdicts.json``.

Standard library only. Reads ``runs/config.json`` and ``runs/replications.jsonl``.
"""

import json
import math
import os
from pathlib import Path
from statistics import NormalDist

NOMINAL = 0.95
Z = NormalDist().inv_cdf(0.975)
RULE = (
    "supported if the upper bound of the 95% Wilson interval of the observed coverage is below "
    "0.95, not supported if its lower bound is at least 0.95, otherwise inconclusive"
)


def wilson(successes: int, trials: int, z: float = Z) -> tuple[float, float]:
    """The Wilson score interval for a binomial proportion (Wilson 1927)."""
    p = successes / trials
    denominator = 1 + z * z / trials
    centre = (p + z * z / (2 * trials)) / denominator
    half = z * math.sqrt(p * (1 - p) / trials + z * z / (4 * trials * trials)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


def verdict(lower: float, upper: float) -> str:
    if upper < NOMINAL:
        return "supported"
    if lower >= NOMINAL:
        return "not supported"
    return "inconclusive"


def main() -> None:
    model = Path(os.environ["SM_MODEL_DIR"])
    config = json.loads((model / "runs" / "config.json").read_text())
    lines = (model / "runs" / "replications.jsonl").read_text().splitlines()
    rows = [json.loads(line) for line in lines]
    if len(rows) != config["replications"]:
        raise SystemExit(f"expected {config['replications']} replications, found {len(rows)}")
    covered = sum(row["covered"] for row in rows)
    lower, upper = wilson(covered, len(rows))
    h1 = {
        "verdict": verdict(lower, upper),
        "estimate": covered / len(rows),
        "interval": [lower, upper],
        "rule": RULE,
    }
    (model / "verdicts.json").write_text(json.dumps({"hypotheses": {"H1": h1}}, indent=2) + "\n")


if __name__ == "__main__":
    main()
