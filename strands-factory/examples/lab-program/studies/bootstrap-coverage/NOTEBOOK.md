# Notebook: coverage of the percentile bootstrap for an exponential mean at n = 30

One entry per test, oldest first. The plan and the job blocks of a test are pushed before its jobs
start, so the commit each job ran at holds its plan. Add lines anywhere, but never change or delete
a pushed line: a correction is a new line that says what it corrects. Dead ends stay.

## T1: coverage at n = 30, two seeds

Plan:
- Hypothesis: the coverage is below 0.95, because the percentile interval does not correct for the
  skew of the exponential distribution.
- Design: n = 30, R = 10,000 replications, B = 2,000 resamples. The seed varies (1 and 2). Each
  job's `summary.json` gives the coverage and its 95% Wilson interval.
- If it holds: both Wilson intervals lie below 0.95, so T2 varies B or n to test whether the
  shortfall survives. If it fails: an interval holds 0.95, so T2 adds replications.

```job t1-s1
{"entrypoint": "run.py", "analysis": "summarize.py",
 "args": {"seed": 1, "n": 30, "replications": 10000, "bootstrap": 2000},
 "instance_type": "ml.m5.large", "instance_count": 1, "max_runtime_minutes": 15}
```

```job t1-s2
{"entrypoint": "run.py", "analysis": "summarize.py",
 "args": {"seed": 2, "n": 30, "replications": 10000, "bootstrap": 2000},
 "instance_type": "ml.m5.large", "instance_count": 1, "max_runtime_minutes": 15}
```
