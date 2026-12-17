# Goals: lab-brief

Verify with tools: re-read the written file and check items against the gatherers' tool results.

- The brief exists at the output path (`lab-brief-<date>.md` when a directory was given) and the
  TL;DR was printed. Described but not written does not clear.
- One `lab-brief/gatherer` subagent ran per source on the `fast` tier, or the brief says which
  source was skipped and why.
- Nothing fabricated: spot-check one item per section against a tool result in the transcript. A
  paper, study or verdict no tool returned is a hard failure.
- Every item has a real link. Every paper is dated inside the window by a tool result.
- Lab items quote rows and verdicts as FINDINGS.md and RESULTS.md state them, negative results
  included, and say which rows are learnings and which are validated.
- Papers are capped at 8 and ranked by the agenda topics, or the fallback is stated.
- Both sections present. An empty or failed source is one honest line. The TL;DR says nothing the
  sections do not.
- One unbroken line per bullet, and no em or en dashes.
