# Findings

The lab's learnings and validated claims, one row each. A merged study PR adds its rows. Negative
results get rows too.

Status is `learning` (from exploration tests), `supported`, `not supported` or `inconclusive`
(only from a validation run's `verdicts.json`), or `retracted`. A learning may be negative. Every
number comes from a recorded job, never from a sandbox run.

| ID | Finding | Status | Effect | Interval | Evidence | Study |
|---|---|---|---|---|---|---|
| F1 | <one line> | learning | <estimate or —> | <[low, high] or —> | T3: `<job>`, `<job>` | #<PR> |
| F2 | <one line> | supported | <from verdicts.json> | <from verdicts.json> | `<output>` (`<job>`) | #<PR> |

Nobody edits an old row. A retraction keeps its row, sets the status to `retracted`, and links the
reason.
