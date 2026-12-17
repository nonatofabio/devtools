# Results: <study title>

Validation: [VALIDATION.md](VALIDATION.md), approved by @<login> at <SHA> in #<PR>.
Evidence: `s3://<bucket>/jobs/<job-name>/output/model.tar.gz` (`verdicts.json` and `runs/`).

Write this file only from `verdicts.json` and the run files, after the validation jobs. Every
number links to the file it came from. NOTEBOOK.md holds the exploration.

## Verdicts

One row per hypothesis and job spec, then the combined status by VALIDATION.md's rule for
combining the specs.

| Hypothesis | Spec | Verdict | Estimate | Interval | Rule |
|---|---|---|---|---|---|
| H1 | validate | <supported, not supported or inconclusive> | <from verdicts.json> | <from verdicts.json> | <the frozen rule> |
| H1 | combined | <the status the combining rule gives> | <the deciding spec's> | <the deciding spec's> | <the combining rule> |

## What this means

<two to four sentences. Report a `not supported` or `inconclusive` result as plainly as a
supported one.>

## Deviations from the validation plan

<how the approved jobs ran differently from VALIDATION.md (a failed spec, a stopped job), why,
and whether it could change a conclusion. Or "None." A change to a frozen file is never a
deviation: it voids the validation run.>

## Limitations

<what the design cannot rule out>

## FINDINGS.md rows

<the rows this study adds, each with its hypothesis, such as `H1 → F7`>

## Refresh comparison

<Only for a refresh, whose STUDY.md starts with `Refresh of #<N> (<original slug>)`. Delete this
section otherwise. The original columns quote the original FINDINGS.md row.>

| Hypothesis | Original row | Original | Refresh | Change |
|---|---|---|---|---|
| H1 | F3 | supported, 0.042 [0.011, 0.073] | not supported, 0.004 [-0.020, 0.028] | ⚠ changed |
