# Goals: research-review

Verify with tools: transcript `subagent` calls, the record file, the posted review, one finding
checked in the PR.

- Routing names the passes run and why. The routed passes ran as independent `subagent` calls, or
  from the read role file with the warm run disclosed.
- At least one pass ran on `outside`, or the review details say the tier was unavailable and which
  pass ran on `advanced` instead.
- Every pass got the record: the caller's `run_job list` output, or a `run_job(action="list")` call
  in the transcript. No other `run_job` action ran.
- The freeze line came from SKILL.md's command and the TL;DR states it exactly. With the agent's
  own latest **Validation jobs** SHA S, approved by a maintainer: `Freeze: approved at <S>` (S an
  ancestor of the head, since then only RESULTS.md edits and added NOTEBOOK.md and FINDINGS.md
  lines, no deletion, no mode change), else `Freeze: void at <S>` and a 🔴 finding. With no S:
  `Freeze: not approved` (VALIDATION.md in the PR) or `Freeze: none (exploration only)`. A missing
  approval is not a finding.
- The methods pass reports, per learning, which choices a test varied and whether the learning
  survived. It checked that NOTEBOOK.md lost no line and that each job's commit holds its plan.
  Every validation block uses only the values of VALIDATION.md's `Untouched: <arg> = <values>`
  line, and no exploration job used one of them.
- The reproducibility pass, when routed, reports new-seed re-runs, one alternative choice and a
  planted-defect control with commands and output, done in disposable copies.
- The claims pass, when routed, traced every number to its source, or lists it as untraced: a
  planned input to a committed job block, STUDY.md or VALIDATION.md, a result to a job in the
  record and its output file, an accounting value to the record. No `learning` reads as validated.
- Each posted finding has `file:line` or a quoted number, its tier matches its materiality, and the
  checked finding holds. Nits are not inline. A null result or a dead end is not a finding.
- The TL;DR and each inline finding fit 15 visible lines, with evidence collapsed. No invented
  runs, numbers or controls.
- Exactly one review posted, with event `COMMENT` (never `APPROVE`), and one valid `work-product`
  block last with `kind: "review"`.
