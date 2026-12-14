# Goals: replicate

Verify with tools: the transcript, the `subagent` call, the posted comment, the re-run output.

- The claim was snapshotted once (paper link, table, number, reported spread, direction, setup,
  compute) and passed verbatim; the oracle was stated before the first run and did not move.
- The data check (public, licensed for the use, no personal data) is on record.
- The `replicate/replicator` role ran as a `subagent` on the `advanced` tier, or the warm run is
  disclosed with the reason. Skipping it is allowed only for no number in the claim, or a
  paper-scale cost shown by arithmetic to be past the cap with no reduced scale to try.
- The verdict is the first row of the verdict table in SKILL.md that matches the replicator's
  SCALE, PATH A, PATH B and DIRECTION lines. Recompute it from those lines; a mismatch fails.
- "Not replicated" shows a paper-scale run, and each path that did not run has its reason
  (`not-provided`, `not-runnable`, `blocked` with the missing detail). A reduced-scale run never
  yields "Replicated" or "Not replicated".
- Every number in the comment appears in the deciding output, the paper or the cost arithmetic.
  No invented run, seed or value.
- Before posting, the orchestrator re-ran the deciding script and its output gave the same
  verdict; a different output meant no comment.
- At most one comment, on a repository the deployment manages, labeled exploratory. No FINDINGS.md
  change, no contact with the authors' repository.
