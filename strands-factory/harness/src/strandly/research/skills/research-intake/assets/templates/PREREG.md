# Preregistration: <study title>

Question: #<issue>. Agenda item: <A1>. Author: @<login>.

The PI's approving review of this pull request at its head commit freezes this file, its job
specs and its budget. After that, nothing here changes: RESULTS.md records each deviation.

## Question

<one sentence>

## Hypotheses

- H1: <directional prediction>. H0: <the null>.

## Design

- Conditions: <treatment and baseline>
- Unit of analysis: <item, episode or seed>
- Data: [<dataset>](<source>), <version or commit>, <licence>
- Sample size: <N per condition>, from a power analysis: <minimum effect, alpha, power, and where
  the variance estimate came from>
- Seeds: <list>

## Decision rules

One rule per hypothesis, fixed before any confirmatory run, in the form the analysis writes to
`verdicts.json`:

- H1 is `supported` if <the 95% CI lower bound of the mean difference > 0>, `not supported` if
  <the upper bound < the minimum effect>, and `inconclusive` otherwise.

Combining the job specs: each hypothesis's finding is the `primary` verdict when every other spec
gives the same verdict, and `inconclusive` otherwise. A spec whose `verdicts.json` is missing,
malformed, or holds other hypothesis IDs than this file's counts as giving no verdict. Its
estimate and interval come from `primary`. To freeze another rule, replace this paragraph before
the approval.

## Analysis plan

- Primary metric: <metric>
- Estimator and interval: <for example a paired bootstrap, 10,000 resamples, 95% percentile CI>
- Exclusions: <rule, fixed now>
- Multiple comparisons: <the correction, or "one primary hypothesis">

## Exploratory work so far

<sandbox probes, each labeled exploratory, with links; none of it is evidence for H1>

## Jobs

One block per job spec. The body is strict JSON. `entrypoint` and `analysis` are `.py` paths
relative to this directory. The analysis writes `verdicts.json` to `$SM_MODEL_DIR`. A second spec,
such as `job replication` with other seeds, is frozen by the same approval.

```job primary
{"entrypoint": "run.py", "analysis": "analyze.py", "args": {"seed": 1},
 "instance_type": "ml.m5.xlarge", "instance_count": 1, "max_runtime_minutes": 60}
```

## Budget

<instance type x count x hours = instance-hours; expected wall clock>
