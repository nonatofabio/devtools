# Goals: replicate

Verify with tools: the claim snapshot, the cost arithmetic, the transcript and the posted comment.

- The claim was snapshotted once (link, table, number, spread or stated tolerance, direction,
  setup, compute) and passed verbatim. The oracle comes from the reported spread or the request's
  tolerance, never one the agent chose, and it did not move.
- The data check (public, licensed for the use, no personal data) is on record, and each path's
  cost arithmetic was shown before any run.
- The verdict is the one row of the verdict table in SKILL.md that matches. Recompute it from the
  claim snapshot and the cost arithmetic, and from the replicator's PATH A and PATH B statuses
  only when the replicator ran. A mismatch fails. A reduced-scale probe never changed the verdict.
- Insufficient information and Needs a preregistered study: no re-run, and the short template.
  Decided at step 5 → no replicator call, and the snapshot (no number, or no spread and no
  tolerance) or the arithmetic (no path fits the cap) shows why. Decided after the replicator
  ran → its statuses show no completed path. Every number traces to the paper or the arithmetic.
- Replicated, Partially replicated and Not replicated: the `replicate/replicator` role ran as a
  `subagent` on `advanced` (or the warm run is disclosed), Path B was attempted whenever Path A
  did not meet the oracle, and every result number appears in the deciding run's output. Before
  posting, the orchestrator re-ran the deciding script and got the same statuses; different
  statuses meant no comment.
- No invented run, seed or value.
- At most one comment, on a repository the deployment manages, labeled exploratory. No FINDINGS.md
  change, no contact with the authors' repository.
