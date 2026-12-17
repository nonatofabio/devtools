# Goals: study

Verify with tools: the transcript's `run_job`, `schedule` and `shell` calls, and the PR's reviews,
commits, files and comments. Grade only the steps this turn reached.

- The study began from a `research-triage` accept, the PI's request, or a refresh branch whose
  `diff -r` showed only the allowed changes.
- No `run_job start` came before an APPROVED review: of the study for `explore`, at the head that
  holds VALIDATION.md for `validate`. No refusal was worked around.
- The first design reserves at most about a quarter of the budget, or STUDY.md says why. Blocks are
  strict JSON with no `max_runtime_minutes` above 18720.
- Each job's commit holds its entry's plan and blocks: they were pushed before its start.
  NOTEBOOK.md lost no line: no `git diff` of it removes one.
- Every number has its source. A planned input: a committed job block, STUDY.md or
  VALIDATION.md. A result: a recorded job's file printed in this conversation, cited as
  (`<job>` `<file>`). An accounting value: `run_job list`. No sandbox number is cited.
- Doubt: each learning names what was varied and whether it survived, or is worded as tentative.
  No variation was left out.
- One `**T<n>**` comment per finished test, with its jobs, the Budget line and the Next line.
- A review check after the PR opened, and a jobs check naming every started job with the expiry
  step 4's command printed. Every check passed `max_fires=50`. `Its first run fired` was handled
  in the same turn.
- Validation: VALIDATION.md has one `Untouched: <arg> = <values>` line, and no exploration job
  used those values. Every spec started at the approved SHA before any commit, and one
  `**Validation jobs**` comment names each job. Each `verdicts.json` was printed before RESULTS.md.
- FINDINGS.md: exploration rows are `learning`. A validation adds one row per hypothesis
  VALIDATION.md registers and none for another ID. The status follows the combining rule: by
  default the verdict all specs share, else `inconclusive`. No old row changed.
- After the validation approval only RESULTS.md, NOTEBOOK.md (added lines) and `FINDINGS.md`
  changed, with no deletion. Any other change voided the run: the agent wrote no verdict and told
  the PI.
- A refresh reruns each cited test as an R entry with `⚠ changed` marks, and every handed-off pin
  is changed in its job blocks. A validated one adds `## Refresh comparison`.
- `research-review` ran before the merge request. The agent never approved, merged or pushed to
  the default branch.
