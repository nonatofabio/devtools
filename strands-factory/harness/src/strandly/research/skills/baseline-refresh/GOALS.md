# Goals: baseline-refresh

Verify with tools: the transcript's grep and `diff -r` output, the refresh PRs, their comments and
`git diff` of FINDINGS.md on each refresh branch.

- The change names the artifact, the old and the new version, and a link a `web_fetch` result in
  the transcript shows confirming the new version. A new model or dataset version had its licence
  read at the source.
- The affected studies come from a grep over `studies/` on the default branch that the transcript
  shows. Each lists its pin (`file:line`), its study PR and its non-retracted FINDINGS.md rows. With
  none affected, no PR was opened and the grep output is in the report.
- At most 5 refresh PRs in this conversation, the rest listed. No PR for a study whose refresh slug
  already existed on the default branch or in an open PR.
- Each refresh PR is on `study/<slug>-refresh-<version>`. Its `diff -r` against the original study
  shows only pin lines, the `Refresh of #<PR>` note and the missing RESULTS.md. Recompute it for one
  PR; any other change fails.
- The `study` skill ran each refresh, so its goals apply to each refresh PR as well.
- After the results landed: one `## Refresh comparison` comment per refresh PR, one row per
  hypothesis. The original column matches the FINDINGS.md row and the refresh column matches
  `verdicts.json`. Every changed verdict is marked `⚠ changed` and put to the PI as a question.
- No existing FINDINGS.md row was edited, moved or removed: on each refresh branch the FINDINGS.md
  diff against the default branch has only added lines, and each new row names its original row.
- The agent merged nothing.
