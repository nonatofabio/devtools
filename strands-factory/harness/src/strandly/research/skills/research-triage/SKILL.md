---
name: research-triage
description: >
  Go/no-go on a research question or proposal BEFORE anyone writes a preregistration: novelty
  against prior work and FINDINGS.md, agenda fit, feasibility, statistical power, cost, data
  licence, and what could embarrass the PI. TRIGGER on "should we study this", "triage this
  proposal", "go/no-go", or after research-intake posts a proposal. SKIP once the PI has approved
  the study, and for software tasks (triage). Verdict: accept / defer / redirect / reject /
  escalate.
allowed-tools: shell read use_github web_fetch web_search subagent
---

# Research triage

Decide whether the lab should spend a study on this question. Run the rubric in
`skills/research-triage/assets/roles/assessor.md` yourself. Run it as a `subagent`
(`agent_type="research-triage/assessor"`, default model) when your context is already invested in
the answer, for example when you wrote the proposal in this conversation. It is one judgment, not
a fan-out.

Inputs: the issue and its proposal comment, the program's AGENDA.md and FINDINGS.md, and the
sources the proposal cites. Open the cited sources yourself; a proposal's summary of a paper is a
claim to check, not evidence.

The verdict gates what follows:

- `accept` means "write the preregistration", not "run it". The PI's approval of the study PR at
  its head commit is still the gate for confirmatory work.
- `defer`, `redirect`, `reject` and `escalate` stop work: no PREREG.md, no study branch, no further
  probe. Name the alternative every time: what unblocks a `defer`, the better question or design
  for a `redirect`, the reason for a `reject`, the decision only the PI can make for an `escalate`.
- A data-licence fail is always `reject`.

Report the verdict, the rubric rows with their evidence links, and the alternative. Post nothing
unless asked. End with one `work-product` block (`skills/_shared/work-product-emit.md`,
`kind: "triage"`):

```work-product
{"kind": "triage", "verdict": "redirect", "title": "Does retrieval depth help multi-hop QA?",
 "tldr": "Answered for HotpotQA in FINDINGS F3; redirect to the open-domain variant.",
 "target_url": "https://github.com/example-org/lab-program/issues/12", "repo": "example-org/lab-program", "number": 12}
```
