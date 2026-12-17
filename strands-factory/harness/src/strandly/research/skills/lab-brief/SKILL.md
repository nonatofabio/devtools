---
name: lab-brief
description: >
  Produce the lab's research brief, a short Markdown file plus a TL;DR: (1) Lab, the studies the
  lab's program repositories merged and their FINDINGS.md changes; (2) Papers, new work in the
  lab's arXiv categories and venues, ranked by the agenda. TRIGGER on "lab brief", "research
  digest", "new papers", "what's new in the field", or a scheduled brief. SKIP for a question
  about one paper or study (answer it) and for the software team's brief (brief).
allowed-tools: shell read write edit use_github subagent web_fetch
---

# Lab brief

One scannable brief; every item linked to a real tool result, nothing invented. The invoking
prompt gives the lookback window, the output path, and the program repositories.

## Sources

Edit these bullets to change coverage, nothing else.

**arXiv categories** (Papers section):

- `cs.LG`
- `cs.CL`
- `stat.ML`

**Venues** (Papers section; prefer the venue's own page):

- ICLR, NeurIPS and ICML on OpenReview (`openreview.net`)
- ACL Anthology (`aclanthology.org`)

**Program repositories** (Lab section): the repositories the invoking prompt names, such as
`example-org/lab-program`. None named → the Lab section is one honest line.

## Procedure

1. **Topics.** Read each program's `AGENDA.md` and take its questions as the ranking topics. No
   readable agenda → rank by the topics the prompt names, or by recency.
2. **Gather.** Run one gatherer `subagent` per source in parallel, each with
   `agent_type="lab-brief/gatherer"` and `model="fast"`: one per arXiv category, one per venue
   bullet, one per program repository. Each returns link-bearing bullets or "nothing new". Scoped
   to one source → run only that one.
3. **Merge.** Drop a paper that appears twice (arXiv and a venue); keep the venue link. Rank
   papers by the topics and keep at most 8. Report study rows exactly as the gatherer quoted
   them, and say which are learnings and which are validated: a `learning` row is what the lab's
   tests showed, and only `supported`, `not supported` and `inconclusive` rows are validated. A
   negative learning or a `not supported` row gets the same space as a supported one.
4. **Write.** The TL;DR last (1-2 lines, nothing that is not below). `write` the file (a directory
   → `lab-brief-<today>.md`) and print the TL;DR.

### Gatherer tasks

- **arXiv category**: "List papers in `<category>` submitted in `<window>` about `<topics>`. For
  each topic, fetch `https://export.arxiv.org/api/query?search_query=cat:<category>+AND+abs:%22<topic>%22&sortBy=submittedDate&sortOrder=descending&max_results=25`
  with `shell` (`curl -s`, 3 seconds between calls as the API asks), or with `web_fetch` when
  the sandbox has no network. Keep entries
  whose `<published>` date is in the window. At most 5 bullets: title, the `arxiv.org/abs` link,
  and the claim from the abstract in one line."
- **Venue**: "Find papers or accepted-paper lists from `<venue>` published in `<window>` about
  `<topics>`. Use `web_search` with natural-language queries that name the venue, the month and
  the year, then `web_fetch` the page to confirm the date. Drop anything you cannot date. At most
  4 bullets."
- **Program repository**: "Via `use_github`, list the PRs merged in `<repo>` in `<window>` that
  touch `studies/` or `FINDINGS.md`. For each, quote the FINDINGS.md rows its diff adds or
  changes with their status (`learning` or a validated verdict), and the verdicts from its
  RESULTS.md when it has one, with the PR link."

## Format

```markdown
# Lab brief: <YYYY-MM-DD>

## TL;DR
- <1-2 line summary of everything below>

## Lab
- **<study>**: <learning | validated: H1 verdict>, <the finding, estimate and interval as the row states them> ([#<PR>](link))

## Papers
- **<title>**: <the claim, as the authors state it>; <why it matters to the agenda> ([arXiv](link))
```

Both sections always present; an empty one is a single honest line ("No studies merged in the
window.", "arXiv API unavailable; papers section skipped."). Each bullet is one unbroken line. No
em dashes or en dashes.
