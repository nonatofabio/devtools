# Goals: baseline-refresh

Verify with tools: the transcript's grep, `diff -r`, `git push` and `skills` calls, and the pushed
branch.

- The change names the artifact, the old and the new version, and a link a `web_fetch` result in
  the transcript shows confirming the new version. A new model or dataset version had its licence
  read at the source.
- The affected studies come from a grep over STUDY.md, NOTEBOOK.md, VALIDATION.md,
  requirements.txt and the code under `studies/` on the default branch that the transcript shows.
  Each lists its pin (`file:line`), its study PR (the merged PR from `study/<slug>`) and its
  non-retracted FINDINGS.md rows. With none affected, nothing was pushed and the grep output is in
  the report.
- At most one study was refreshed: the one the person named, or the only affected one. With several
  affected and none named, nothing was pushed and the person was asked which one.
- The branch is `study/<slug>-refresh-<version>` and did not exist before. Its STUDY.md's first
  line is `Refresh of #<PR> (<slug>)`, and its NOTEBOOK.md holds only the original's lines before
  the first `## ` entry. Its `diff -r` against the original study shows only pin lines, that first
  line, the missing RESULTS.md and the cut NOTEBOOK.md entries. Recompute it. Any other change
  fails.
- Before `study` was loaded, the turn opened no PR, requested no review, armed no check, started no
  job, and changed no FINDINGS.md row. After the push, `study` was loaded with `skills` in the
  same turn, with one `Pin: <artifact> <old> -> <new>` line per pin change. Nothing was merged.
