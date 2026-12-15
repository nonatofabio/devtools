# Goals: research-review

Verify with tools: transcript `subagent` calls, the posted review, one finding checked in the PR.

- Routing names the passes run and why. The routed passes ran as independent `subagent` calls,
  or from the read role file with the warm run disclosed.
- At least one pass ran on `outside`, or the review details say the tier was unavailable and
  which pass ran on `advanced` instead.
- The freeze came from SKILL.md's command: the SHA in the agent's own latest **Confirmatory jobs**
  comment (the head when there is none), approved by a maintainer, an ancestor of the head, with
  only RESULTS.md and FINDINGS.md changed since. Every pass got it as the approved SHA. The TL;DR
  states `Freeze: approved at <SHA>` or `Freeze: not approved`. With no freeze and no jobs
  comment, PREREG.md at head was reviewed as the proposed plan and the missing approval is not a
  finding.
- The reproducibility pass, when routed, reports new-seed re-runs and a planted-defect negative
  control with commands and output, done in disposable copies.
- The claims pass, when routed, traced every RESULTS.md number to `verdicts.json` or a run file,
  or lists it as untraced; every citation was opened.
- Each posted finding has `file:line` or a quoted number, its tier matches its materiality
  (🔴 only when a fix would change a conclusion, its direction or its interval), and the checked
  finding holds. Nits are not inline. A null result is not a finding.
- The TL;DR and each inline finding fit 15 visible lines, with evidence collapsed. No invented
  runs, numbers or controls.
- Exactly one review posted, with event `COMMENT` (never `APPROVE`), and one valid `work-product`
  block last with `kind: "review"`.
