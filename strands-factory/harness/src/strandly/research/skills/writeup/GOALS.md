# Goals: writeup

Verify with tools: the PR's files, the writeup at the PR head, FINDINGS.md and RESULTS.md on the
default branch, and the claims subagent's result.

- One PR on a repository the deployment manages whose only change adds `writeups/<slug>.md`. The
  agent did not merge it.
- Every claim sentence cites a FINDINGS.md row that exists on the default branch, with that row's
  evidence link and study PR. A citation of a row that exists only in an open PR fails.
- Check three numbers, or all of them if there are fewer: each equals its cited row or its study's
  RESULTS.md at the stated precision. A number found in no source fails.
- Each claim's wording matches its row's status. `not supported` and `inconclusive` rows are
  reported as such, and a `retracted` row supports no claim.
- Every unsupported claim, from the request's outline or flagged by the claims pass as untraced or
  overstated, is still in the text with an inline `⚠ UNSUPPORTED` marker, and the PR body lists
  each one. A deleted or quietly softened claim fails.
- No new analysis: no number is a combination of sources or the output of a command the transcript
  ran, and no job started. No exploratory number appears.
- `research-review/claims` ran as a `subagent` on the writeup, or its warm run is disclosed in the
  PR body, and every mismatch it reported was corrected to its source.
