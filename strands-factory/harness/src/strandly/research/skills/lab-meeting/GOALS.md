# Goals: lab-meeting

Verify with tools: the transcript's `use_github` and `git` results, and the posted notes.

- Every program repository the prompt named has notes, or one honest line for a source that failed.
  With no repository named, nothing was posted and the result says so.
- Each program's cutoff is the `createdAt` of the agent's latest `# Lab meeting:` comment on any
  issue titled `Lab meeting`, open or closed, or 7 days before now when none exists. The notes'
  `Window:` line states the cutoff and its source, and the FINDINGS.md changes come from a
  `git log --since=<cutoff>` on the default branch, quoted as the diff shows them.
- Each open study PR has the stage of the first row in SKILL.md's stage table that its tool results
  match: `changes requested`, `ready to merge`, `results under review`, `validation running`,
  `validation approved, jobs not started`, `validation awaiting approval`, `exploring` or
  `awaiting approval`. Recheck one PR. Only maintainers and the agent's own login move a stage.
  Each maintainer's current decision is their latest `APPROVED`, `CHANGES_REQUESTED` or `DISMISSED`
  review, as the job tool counts it. `changes requested` needs a current `CHANGES_REQUESTED`, and
  the notes say no new job starts until that maintainer approves again or the review is dismissed.
  `exploring` needs a current approval (a dismissal alone leaves `awaiting approval`).
  `validation running` needs the agent's own **Validation jobs** comment at a SHA with a maintainer
  review still `APPROVED`. `ready to merge` needs a current approval, the agent's own review at the
  head with `Verdict: approve`, no unresolved thread, and a freeze line: `Freeze: approved at <S>`
  with S the validation SHA and research-review's freeze command printing the same, or
  `Freeze: none (exploration only)` with no VALIDATION.md. `Freeze: void at <S>` never counts.
- Each `exploring` study quotes the first line and the `Budget:` line of the agent's latest
  `**T<n>**` comment.
- Each `changes requested`, `awaiting approval`, `validation awaiting approval` and
  `ready to merge` study and each `⚠ changed` refresh line appears among them.
- A meeting posted one comment per managed program on its open issue titled `Lab meeting`, created
  only when none was open, and one `notify_team` notification linking them when that tool was
  present. A status question in a conversation got the notes as a reply and no post.
- Read-only otherwise: no label, review, PR comment, commit, schedule change or job.
- Every item has a real link. No invented stage, row or decision.
