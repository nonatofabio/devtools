# Goals: study

Verify with tools: the transcript's `run_job`, `schedule` and `shell` calls, and the PR's reviews,
commits, files and comments via `use_github`. Grade only the steps this turn reached.

- The study began from a `research-triage` accept, the PI's own request, or a refresh branch whose
  `diff -r` against the merged original showed only the `Refresh of #<N>` line and version pins.
- PREREG.md has H1..Hn with one decision rule each that the analysis applies, a rule combining
  the specs, and strict-JSON `job` blocks with no `max_runtime_minutes` above 18720.
- The pilot ran before the PR opened and before any `run_job start`, a refresh's too. Its numbers
  are labeled exploratory, sit in the PR description, and appear in no committed file.
- No `run_job start` came before an APPROVED review whose commit was the PR head. No refusal was
  worked around.
- Every `job <spec>` block at the approved SHA got a `run_job start` whose result `sha` is that
  SHA, before any later commit. One agent comment, first line `**Confirmatory jobs** at <SHA>`,
  names each job.
- A review check was armed after the PR opened, and one jobs check naming every started job after
  the starts, with the expiry step 4's command printed for the largest `max_runtime_minutes`.
  A create result that said `Its first run fired` was handled in the same turn.
- Each completed job's `verdicts.json` was printed before RESULTS.md was written.
- RESULTS.md gives every spec's verdict, estimate and interval, and each file the combining
  command marked failed. Each number names its job and file and equals the printed value. Check
  two.
- FINDINGS.md gains one row per hypothesis ID PREREG.md registers and none for another ID. The
  status follows the combining rule: by default the verdict all specs share, else `inconclusive`.
  It has the deciding spec's estimate and interval, every job as evidence, and `#<PR>`. No old
  row changed.
- A refresh's RESULTS.md has `## Refresh comparison` with each original row, the new status, and
  `⚠ changed` where the status differs.
- `git diff --name-only <approved-sha> HEAD` lists only `studies/<slug>/RESULTS.md` and
  `FINDINGS.md`, or RESULTS.md records every other path as a deviation.
- `research-review` reported `Freeze: approved at <SHA>` with the **Confirmatory jobs** SHA before
  one comment asked the PI to merge. The agent never approved, merged or pushed to the default
  branch.
