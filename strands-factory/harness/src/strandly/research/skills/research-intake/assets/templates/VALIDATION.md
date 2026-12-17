# Validation: <the claim, short>

Study: [STUDY.md](STUDY.md). Tests behind the claim: T<n>, T<m>.

The PI's approving review of this pull request at its head commit freezes this file, its job specs
and the study code. After that, only RESULTS.md, NOTEBOOK.md (added lines) and FINDINGS.md change:
RESULTS.md records each other change as a deviation.

## Claim

<one sentence that the exploration found and the lab wants to state outside the lab>

## The untouched test

<what this test uses that no exploration job used: new seeds, held-out data, another model, or
another operating point>

What the exploration used, from `run_job list`: <seeds, data, models>. No job below shares one.

## Hypotheses

- H1: <the claim as a directional prediction>

## Decision rules

One rule per hypothesis, in the form the analysis writes to `verdicts.json`:

- H1 is `supported` if <the 95% CI lower bound of the mean difference > 0>, `not supported` if
  <the upper bound < the minimum effect>, and `inconclusive` otherwise.

Combining the job specs: each hypothesis's finding is the `validate` verdict when every other spec
gives the same verdict, and `inconclusive` otherwise. A spec whose `verdicts.json` is missing,
malformed, or holds other hypothesis IDs than this file's counts as giving no verdict. Its
estimate and interval come from `validate`. To freeze another rule, replace this paragraph before
the approval.

## Analysis plan

- Primary metric: <metric>
- Estimator and interval: <for example a paired bootstrap, 10,000 resamples, 95% percentile CI>
- Exclusions: <rule, fixed now>
- Multiple comparisons: <the correction, or "one hypothesis">
- How likely the rule is to give the right verdict, when you can say: <the chance, and how>

## Jobs

One block per job spec. The body is strict JSON. `entrypoint` and `analysis` are `.py` paths
relative to the study directory. The analysis writes `verdicts.json` to `$SM_MODEL_DIR`. A second
spec, such as `job validate-2` with other seeds, is frozen by the same approval.

```job validate
{"entrypoint": "run.py", "analysis": "analyze.py", "args": {"seed": 101},
 "instance_type": "ml.m5.xlarge", "instance_count": 1, "max_runtime_minutes": 60}
```

## Budget

<what the validation jobs reserve: instance type × count × hours = instance-hours>
