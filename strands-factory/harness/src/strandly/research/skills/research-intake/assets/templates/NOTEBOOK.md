# Notebook: <study title>

One entry per test, oldest first. The plan and the job blocks of a test are pushed before its jobs
start, so the commit each job ran at holds its plan. Add lines anywhere, but never change or delete
a pushed line: a correction is a new line that says what it corrects. Dead ends stay.

Each job block's body is strict JSON. `entrypoint` and `analysis` are `.py` paths relative to the
study directory. The analysis writes `summary.json` to `$SM_MODEL_DIR`. Spec names are `t<n>` or
`t<n>-<suffix>`: at most 16 characters of `a-z`, `0-9` and `-`, unique in this file.

After its jobs end, an entry gets four new lines below its blocks. Each number names its source,
as (`<job>` `summary.json`) or (`<job>` `runs/<file>`):

- `Jobs:` each job name from `run_job list`, its status and its hours.
- `What we saw:` each number with its source.
- `What we learned:` the learning, how strongly, how many tests stand behind it, what was varied.
- `Next:` `T<n+1>: <title>`, or `stop exploring: <why>`.

## T1: <short title>

Plan:
- Hypothesis: <what we expect and why>
- Design: <what varies, what stays fixed, the scale>
- If it holds: <the next step>. If it fails: <the next step>.

```job t1
{"entrypoint": "run.py", "analysis": "summarize.py", "args": {"seed": 1},
 "instance_type": "ml.m5.large", "instance_count": 1, "max_runtime_minutes": 30}
```
