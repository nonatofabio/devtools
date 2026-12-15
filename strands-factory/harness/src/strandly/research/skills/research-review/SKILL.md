---
name: research-review
description: >
  Independent review of a study PR (PREREG.md, study code, RESULTS.md): parallel methods,
  statistics, reproducibility and claims passes, findings tiered on whether a fix would change a
  conclusion, then ONE posted review. TRIGGER on "review this study", "check this
  preregistration", "review the results", or a PR that touches `studies/`. SKIP for software PRs
  (code-review), proposals (research-triage), and checking a paper's claim (replicate).
allowed-tools: shell read write edit use_github subagent web_fetch
---

# Research review

You orchestrate; findings come from fresh-context passes you run as `subagent`s. Your context is
biased once you have read the study, so a pass run warm is worth less than a fresh one.

**The rule that matters most: a false finding costs the PI's trust.** Every posted finding points
at a concrete, evidenced problem the author does not already know. Precision over recall. A null
or negative result is never a finding by itself.

## Pipeline

1. **Route (you).** `git fetch origin pull/<N>/head:pr-<N>` and `git checkout pr-<N>`. Read the
   diff, PREREG.md, RESULTS.md if present, the question issue, and the approving reviews with
   their commit SHAs. Record the head and base SHAs and the freeze. The candidate is the SHA on
   the first line of the latest **Confirmatory jobs** comment by your own GitHub login, because
   the jobs ran there. With no such comment, the candidate is the head. A later approval never
   moves the freeze. The candidate is the freeze when a maintainer approved it (a reviewer other
   than you whose `/repos/<owner>/<repo>/collaborators/<login>/permission` role is `admin` or
   `maintain`), it is an ancestor of the head, and only the study's RESULTS.md and FINDINGS.md
   changed since. This prints the freeze, or nothing:

   ```bash
   JOBS_SHA="<the comment's SHA, or empty>" APPROVED="<every SHA a maintainer approved>" STUDY="studies/<slug>"
   S="${JOBS_SHA:-$(git rev-parse HEAD)}"
   echo " $APPROVED " | grep -q " $S " && git merge-base --is-ancestor "$S" HEAD \
     && ! git diff --name-only "$S" HEAD | grep -qvxF -e "$STUDY/RESULTS.md" -e FINDINGS.md && echo "$S"
   ```

   No freeze and no jobs comment → the PR is a proposed plan: the passes review PREREG.md at head,
   the TL;DR reports `Freeze: not approved`, and the missing approval is never a finding. No
   freeze although a jobs comment exists → the jobs no longer match the PR: report
   `Freeze: not approved` and a 🔴 finding. Then pick passes:

   | Pass | Role (`agent_type`) | Model | Run when |
   |---|---|---|---|
   | Design, controls, confounds, deviations | `research-review/methods` | `outside` | always |
   | Power, estimators, intervals, decision rules | `research-review/statistics` | `advanced` | PREREG.md or the analysis changed |
   | New seeds, planted-defect control | `research-review/reproducibility` | default | study code changed |
   | Numbers and citations traced to sources | `research-review/claims` | default | RESULTS.md, FINDINGS.md or cited prose changed |

   `outside` is a model family other than yours. When the `subagent` tool's model choices do not
   list it, run the methods pass on `advanced` and say so in the review details.

2. **Run the routed passes as parallel `subagent`s.** Each task gets the PR URL, both SHAs, the
   freeze as the approved SHA (or `none`), the study directory, the question issue, and the evidence location
   RESULTS.md names. Paths, not contents. Pass the role as `agent_type`; don't pass `tools`. If a
   pass fails twice, run it yourself from its role file
   (`skills/research-review/assets/roles/<role>.md`) and say so.

3. **Dedupe and tier (you).** Merge findings with one root cause. Drop anything without a
   `file:line` or a quoted number, and anything that does not hold when you re-check it. Tier on
   materiality:
   - 🔴 blocking: a fix would change a conclusion, its direction, or its interval. For example: a
     confirmatory claim from a sandbox run, a decision rule changed after the data, an analysis
     that departs from the frozen plan with no recorded deviation, a number that does not match
     `verdicts.json`, a planted defect the analysis does not catch, PREREG.md changed after the
     approval with no new approval.
   - 🟡 should-fix: the effect on a conclusion is bounded and you can say the bound. For example: a
     harmless deviation with no note, a weaker interval method that leaves the verdict unchanged.
   - ⚪ nit: wording, layout, style. Appendix only.
   Problems in already-merged studies go to one appendix line each, never inline.

4. **Post one review** via `use_github` with event `COMMENT`, on a program repository the
   deployment manages (elsewhere return the draft). Never submit an `APPROVE` review: a
   maintainer's approval freezes the study, and only the PI gives it.
   - TL;DR comment: verdict (approve / changes-requested, as text), one headline, the freeze
     status (`Freeze: approved at <the freeze SHA>` or `Freeze: not approved`), ≤15
     visible lines. Below the fold in `<details>`: what you verified (SHAs, commands, seeds,
     controls), the passes run and on which model, Questions, and Appendix (nits).
   - Inline comments for 🔴 and the top few 🟡 only. Each: a bold one-line title naming the
     conclusion at risk; the claim or line; expected and observed; why it changes or bounds the
     conclusion; a fix. Each fits 15 visible lines. Evidence goes in the same comment, collapsed:
     `<details><summary>Reproduction details</summary>` for an executed check,
     `<details><summary>Evidence details</summary>` for a source-only one that says nothing ran.
   - Never invent a run, a number or a control. Re-runs are labeled exploratory.

5. **Emit the `work-product` block last**: `skills/_shared/work-product-emit.md`,
   `kind: "review"`, every finding including suppressed ones.

## Follow-up reviews

If the delta only fixes findings you filed, review it yourself. Lead with each previous finding's
status: ✅ fixed, ⚠ fixed but introduced X, 🔴/🟡 still open, ↩ withdrawn. Resolve only the threads
you opened whose fix you verified. A new behavior, a changed decision rule or a new result →
full pipeline.
