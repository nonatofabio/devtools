# Findings

One row per claim. A merged study PR adds or updates its rows. Negative results get rows too.

Status is one of `supported`, `not supported`, `inconclusive`, `retracted`. Effect and interval
come from the study's `verdicts.json`, never from a sandbox run.

| ID | Claim | Status | Effect | Interval | Evidence | Study |
|---|---|---|---|---|---|---|
| F1 | <the claim, one line> | supported | <estimate> | [<low>, <high>] | [verdicts.json](<link>) | #<PR> |

A retraction keeps its row, sets the status to `retracted`, and links the reason.
