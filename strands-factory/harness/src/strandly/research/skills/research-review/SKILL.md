---
name: research-review
description: >
  Independent review of a study PR (STUDY.md, NOTEBOOK.md, VALIDATION.md, code, RESULTS.md):
  parallel methods, statistics, reproducibility and claims passes that grade doubt and the job
  record, findings tiered on whether a fix would change a learning or a verdict, then ONE posted
  review. TRIGGER on "review this study", "check this validation plan", "review the results", or a
  PR that touches `studies/`. SKIP for software PRs (code-review), proposals (research-triage), and
  checking a paper's claim (replicate).
allowed-tools: shell read write edit use_github subagent web_fetch run_job
---

# Research review

You orchestrate. Findings come from fresh-context passes you run as `subagent`s. Your context is
biased once you have read the study, so a pass run warm is worth less than a fresh one.

**The rule that matters most: a false finding costs the PI's trust.** Every posted finding points
at a concrete, evidenced problem the author does not already know. Precision over recall. A null
or negative result, or a dead end, is never a finding by itself.

The review grades doubt, not conformance. A study explores: it runs tests, learns, and designs the
next test. Ask of each learning which of its own choices the study varied (resolution or scale,
parameters, seeds, method, model, analysis), and whether the learning survived. Only a claim that
leaves the lab goes through validation, and only there does a frozen plan apply.

## Pipeline

1. **Route (you).** `git fetch origin pull/<N>/head:pr-<N>` and `git checkout pr-<N>`. Read the
   diff, STUDY.md, NOTEBOOK.md, VALIDATION.md and RESULTS.md if present, the question issue, and
   the reviews with their commit SHAs. Record the head and base SHAs.
   - **The record.** The caller gives you the `run_job list` output for the PR and the study.
     When no caller gave it, call `run_job(action="list", pr_url=<PR URL>, study=<study path>)`.
     It is read-only. Never call `run_job` with another action. Save the output to a file in your
     scratch directory: that file is the record every pass reads.
   - **The validation SHA.** The caller gives it, or you read it: the SHA on the first line of the
     latest **Validation jobs** comment by your own GitHub login, when a maintainer (a reviewer
     other than you whose `/repos/<owner>/<repo>/collaborators/<login>/permission` role is `admin`
     or `maintain`) approved that SHA. Otherwise there is none. A later approval never moves it.
   - **The freeze line.** This prints it. With a validation SHA S, the freeze holds only when S
     is an ancestor of the head and every change since S adds or edits
     `studies/<slug>/RESULTS.md`, or adds lines to `studies/<slug>/NOTEBOOK.md` or `FINDINGS.md`.
     Any other change voids it: another path, a deleted file, a lost NOTEBOOK.md or FINDINGS.md
     line, or a file mode change.

   ```bash
   VAL_SHA="<the validation SHA, or empty>" STUDY="studies/<slug>"
   if [ -n "$VAL_SHA" ]; then
     if git merge-base --is-ancestor "$VAL_SHA" HEAD \
       && git diff --no-renames --name-status "$VAL_SHA" HEAD | awk -v s="$STUDY" \
         '!($1 ~ /^[AM]$/ && ($2 == s "/RESULTS.md" || $2 == s "/NOTEBOOK.md" || $2 == "FINDINGS.md")) { exit 1 }' \
       && git diff --numstat "$VAL_SHA" HEAD -- "$STUDY/NOTEBOOK.md" FINDINGS.md | awk '$2 != "0" { exit 1 }' \
       && ! git diff --summary "$VAL_SHA" HEAD | grep -q "mode change"
     then echo "Freeze: approved at $VAL_SHA"
     else echo "Freeze: void at $VAL_SHA"; fi
   elif [ -f "$STUDY/VALIDATION.md" ]; then echo "Freeze: not approved"
   else echo "Freeze: none (exploration only)"; fi
   ```

   - `Freeze: approved at <S>` → the passes check the validation against VALIDATION.md at S.
   - `Freeze: void at <S>` → a frozen file changed after the validation approval, so the
     validation run is void: a 🔴 finding. A new validation needs a new approval at the head and
     new validation jobs.
   - `Freeze: not approved` → VALIDATION.md is a proposed plan: review it as a plan. A missing
     approval is never a finding.
   - `Freeze: none (exploration only)` → the study has no VALIDATION.md, so no plan is frozen.

   Then pick passes:

   | Pass | Role (`agent_type`) | Model | Run when |
   |---|---|---|---|
   | Design, doubt, the record, the validation freeze | `research-review/methods` | `outside` | always |
   | Spread, tests behind each learning, validation rules | `research-review/statistics` | `advanced` | NOTEBOOK.md, VALIDATION.md or an analysis changed |
   | New seeds, an alternative choice, planted-defect control | `research-review/reproducibility` | default | study code changed |
   | Numbers traced to jobs, wording against evidence | `research-review/claims` | default | NOTEBOOK.md, RESULTS.md, FINDINGS.md or cited prose changed |

   `outside` is a model family other than yours. When the `subagent` tool's model choices do not
   list it, run the methods pass on `advanced` and say so in the review details.

2. **Run the routed passes as parallel `subagent`s.** Each task gets the PR URL, both SHAs, the
   freeze line, the validation SHA (or `none`), the study directory, the question issue, and the
   record file. Paths, not contents. Pass the role as `agent_type`, and do not pass `tools`. If a pass
   fails twice, run it yourself from its role file
   (`skills/research-review/assets/roles/<role>.md`) and say so.

3. **Dedupe and tier (you).** Merge findings with one root cause. Drop anything without a
   `file:line` or a quoted number, and anything that does not hold when you re-check it. Tier on
   materiality:
   - 🔴 blocking: a fix would change a learning, a verdict, its direction, or its interval. For
     example: a result with no job in the record, a sandbox number cited as a result, a job in the
     record that NOTEBOOK.md does not report, a changed or deleted NOTEBOOK.md line, a job whose
     commit does not hold its entry's plan, a firm learning that no variation tested, a `learning`
     stated as validated, an exploration job that used a value of the `Untouched:` line, a
     `Freeze: void at <S>` line, a number that does not match `summary.json` or `verdicts.json`, a
     planted defect the analysis does not catch.
   - 🟡 should-fix: the effect on a conclusion is bounded and you can say the bound. For example: a
     learning that names fewer tests than stand behind it, a harmless deviation from the validation
     plan with no note.
   - ⚪ nit: wording, layout, style. Appendix only.
   Problems in already-merged studies go to one appendix line each, never inline.

4. **Post one review** via `use_github` with event `COMMENT`, on a program repository the
   deployment manages (elsewhere return the draft). Never submit an `APPROVE` review: a
   maintainer's approval starts exploration or freezes a validation, and only the PI gives it.
   - TL;DR comment: the line `Verdict: approve` or `Verdict: changes-requested`, one headline, the
     freeze line exactly as the command printed it, ≤15 visible lines. Below the fold in
     `<details>`: what you verified (SHAs, the record, commands, seeds, controls), the passes run
     and on which model, Questions, and Appendix (nits).
   - Inline comments for 🔴 and the top few 🟡 only. Each: a bold one-line title naming the
     learning or verdict at risk, the claim or line, expected and observed, why it changes or
     bounds the conclusion, and a fix. Each fits 15 visible lines. Evidence goes in the same comment,
     collapsed: `<details><summary>Reproduction details</summary>` for an executed check,
     `<details><summary>Evidence details</summary>` for a source-only one that says nothing ran.
   - Never invent a run, a number or a control. Your own re-runs are review checks: never cite
     their numbers as results.

5. **Emit the `work-product` block last**: `skills/_shared/work-product-emit.md`,
   `kind: "review"`, every finding including suppressed ones.

## Follow-up reviews

If the delta only fixes findings you filed, or only adds NOTEBOOK.md lines for a new test, review
it yourself with a new record. Lead with each previous finding's status: ✅ fixed, ⚠ fixed but
introduced X, 🔴/🟡 still open, ↩ withdrawn. Resolve only the threads you opened whose fix you
verified. A new learning, VALIDATION.md, or RESULTS.md → full pipeline.
