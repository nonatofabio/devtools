# Goals: lab-meeting

Verify with tools: the transcript's `use_github` and `git` results, and the posted notes.

- Every program repository the prompt named has notes, or one honest line for a source that
  failed. With no repository named, nothing was posted and the result says so.
- Each program's cutoff is the `createdAt` of the agent's latest `# Lab meeting:` comment on any
  issue titled `Lab meeting`, open or closed, or 7 days before now when none exists. The notes'
  `Window:` line states the cutoff and its source, and the FINDINGS.md changes come from a
  `git log --since=<cutoff>` on the default branch, quoted as the diff shows them. A row no command
  showed fails.
- Each open study PR has the stage of the first row in SKILL.md's stage table that its tool results
  match. Recheck one PR. `jobs running` and `ready to merge` count only the agent's own
  **Confirmatory jobs** comment at a maintainer-approved SHA, and `approved, jobs not started` only a
  maintainer's approval at the head. `ready to merge` also needs the agent's own review at the head
  with `approve` and a `Freeze:` SHA equal to that jobs SHA, only RESULTS.md and FINDINGS.md changed
  since (the transcript shows the `git diff --name-only`), no unresolved thread, and no
  maintainer's latest decision `CHANGES_REQUESTED`.
- Every decision for the PI links its issue, PR or comment. Each `awaiting approval` and
  `ready to merge` study and each `⚠ changed` refresh row appears among them.
- A meeting posted one comment per managed program on its open issue titled `Lab meeting`,
  created only when none was open, and one `notify_team` notification linking them when that tool
  was present. A status question in a conversation got the notes as a reply and no post.
- Read-only otherwise: no label, review, PR comment, commit, schedule change or job, and no issue
  other than `Lab meeting` was created.
- Every item has a real link. No invented stage, row or decision.
