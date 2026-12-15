# Results: <study title>

Preregistration: [PREREG.md](PREREG.md), approved by @<login> at <SHA> in #<PR>.
Evidence: `s3://<bucket>/jobs/<job-name>/output/model.tar.gz` (`verdicts.json` and `runs/`).

Write this file only from `verdicts.json` and the run files, after the confirmatory job. Every
number links to the file it came from.

## Verdicts

One row per hypothesis and job spec, then the combined status by PREREG.md's rule for combining
the specs.

| Hypothesis | Spec | Verdict | Estimate | Interval | Rule |
|---|---|---|---|---|---|
| H1 | primary | <supported, not supported or inconclusive> | <from verdicts.json> | <from verdicts.json> | <the frozen rule> |
| H1 | combined | <the status the combining rule gives> | <the deciding spec's> | <the deciding spec's> | <the combining rule> |

## What this means

<two to four sentences. Report a `not supported` or `inconclusive` result as plainly as a
supported one.>

## Deviations from the preregistration

<each change from PREREG.md, why it happened, and whether it could change a conclusion; or
"None.">

## Exploratory results

<anything outside the frozen plan, labeled exploratory; never the basis of a verdict>

## Limitations

<what the design cannot rule out>

## FINDINGS.md rows

<the rows this study adds, each with its hypothesis, such as `H1 → F7`>

## Refresh comparison

<Only for a refresh, whose PREREG.md's first line is `Refresh of #<N> (<original slug>)`; delete
this section otherwise. The original columns quote the original FINDINGS.md row.>

| Hypothesis | Original row | Original | Refresh | Change |
|---|---|---|---|---|
| H1 | F3 | supported, 0.042 [0.011, 0.073] | not supported, 0.004 [-0.020, 0.028] | ⚠ changed |
