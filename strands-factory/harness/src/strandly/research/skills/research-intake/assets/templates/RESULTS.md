# Results: <study title>

Preregistration: [PREREG.md](PREREG.md), approved by @<login> at <SHA> in #<PR>.
Evidence: `s3://<bucket>/jobs/<job-name>/output/model.tar.gz` (`verdicts.json` and `runs/`).

Write this file only from `verdicts.json` and the run files, after the confirmatory job. Every
number links to the file it came from.

## Verdicts

| Hypothesis | Verdict | Estimate | Interval | Rule |
|---|---|---|---|---|
| H1 | <supported, not supported or inconclusive> | <from verdicts.json> | <from verdicts.json> | <the frozen rule> |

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

<the rows this study adds or changes>
