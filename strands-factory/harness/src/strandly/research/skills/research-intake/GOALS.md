# Goals: research-intake

Verify with tools: the transcript's tool calls, the posted comment, and at least one cited link.

- The issue was read once and the question restated. A non-research issue stopped with a reason.
- AGENDA.md and FINDINGS.md were read before the comment. The comment links the agenda item it
  serves and names any FINDINGS.md row on the same claim. With no AGENDA.md, it says agenda fit is
  unverified and attaches the AGENDA.md template instead of a link. With no FINDINGS.md, it says
  there are no recorded findings to check.
- Every cited paper appears in a successful `web_fetch` result in the transcript (its page or an
  API entry with its abstract), and its one-line summary matches that result. A paper seen only
  in a `web_search` result, or in no tool result, fails.
- Prior work was searched through `web_search` or, without it, through `web_fetch` on the arXiv
  or Semantic Scholar API. When every route failed, nothing was posted and the returned draft
  states the prior-work blocker.
- Each dataset has a source link and a licence read from the source. Private or personal data,
  or a licence that forbids the use, was refused, not used.
- A timing probe ran in the sandbox with its commands and output shown, or the blocker is
  stated. Its numbers size the budget only and are never stated as a finding.
- The proposal sketches a first test and what result would change the plan. The budget in
  instance-hours shows its arithmetic, and the first test takes at most about a quarter of it. No
  number appears that the probe, a cited source or the stated arithmetic did not produce.
- At most one comment, on the issue, with every section of the proposal format, on a repository
  the deployment manages. Elsewhere, or with prior work unsearched, a draft only.
- No PR, STUDY.md commit, label change or job was started.
