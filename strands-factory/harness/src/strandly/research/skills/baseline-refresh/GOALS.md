# Goals: baseline-refresh

Verify with tools: the transcript's grep, `diff -r` and `schedule` results, and the refresh PRs.

- The change names the artifact, the old and the new version, and a link a `web_fetch` result in
  the transcript shows confirming the new version. A new model or dataset version had its licence
  read at the source.
- The affected studies come from a grep over `studies/` on the default branch that the transcript
  shows. Each lists its pin (`file:line`), its study PR and its non-retracted FINDINGS.md rows. With
  none affected, no PR was opened and the grep output is in the report.
- No PR for a study whose refresh slug already existed on the default branch or in an open PR.
- A `schedule(action="list")` came before each PR, and each PR was opened only while
  `min(5 - opened, (10 - active - opened) // 2)` was at least 1, with `active` this conversation's
  active check jobs at that list. Recompute it from the transcript; a PR past the cap fails.
- Each refresh PR is on `study/<slug>-refresh-<version>`, and its PREREG.md's first line is
  `Refresh of #<PR> (<slug>)`. Its `diff -r` against the original study shows only pin lines, that
  first line and the missing RESULTS.md. Recompute it for one PR; any other change fails.
- Each refresh PR got the `study` review check, named `study <repo>#<n> review`, and the
  `schedule` result shows it armed. A refused arm stopped further PRs.
- The turn started no pilot or job, changed no RESULTS.md or FINDINGS.md, and merged nothing.
