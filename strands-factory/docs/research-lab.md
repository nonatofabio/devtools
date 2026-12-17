---
title: "Research lab"
description: "Run a Strands Factory deployment as an applied-science lab: GitHub as the lab, the program repository layout, the research skill pack, and how to enable and check it."
---

# Research lab

A research lab is a Strands Factory deployment that selects the research skill pack, `strandly.research`. The pack's skills serve a principal investigator (PI) and their team. They scope research questions, decide which ones deserve a study, run studies as a series of recorded tests, validate the claims that leave the lab, replicate published claims, review studies, and write a research brief. Every surface works as before: the portal, the CLI, Slack, GitHub `@mentions`, and schedules.

A study explores. The agent designs a test that fits the budget and could support or kill a hypothesis, runs it, learns, and designs the next test. A failed test is a learning. Every test runs as a recorded cloud job, so every result traces to a job. Only a claim that leaves the lab goes through validation: one test on something the exploration never touched, with its decision rule written before it runs.

## GitHub is the lab

The lab keeps GitHub as its substrate. Each lab concept maps to a GitHub object.

| Lab concept | GitHub object |
|---|---|
| Research program | One repository |
| Research question | An issue in that repository |
| Study | A pull request that adds `studies/<slug>/` |
| Study approval and budget | A maintainer's approving review of the pull request, at any commit |
| Validation freeze | A maintainer's approving review at the head commit that holds VALIDATION.md |
| Accepted finding | A merge. Negative results and dead ends merge too |

The PI is a maintainer of the program repository. The PI approves a study and its budget once. The agent then runs tests within the budget without asking again, and reports each one on the pull request. A review that requests changes stops new jobs until that maintainer approves again or the review is dismissed.

One prerequisite holds the single approval: leave GitHub's branch protection setting "Dismiss stale pull request approvals when new commits are pushed" off for a program repository. With the setting on, every push dismisses the study approval, and exploration stops before each new test, because each test pushes its plan before its jobs start. [Research jobs](research-jobs.md#the-approval-rule) gives the details.

Every number has one of three sources:

- A planned input (a seed, a scale, a sample size, a cap, a budget, a job argument) comes from the committed job block, STUDY.md or VALIDATION.md.
- An empirical result comes from an output file of a recorded [research job](research-jobs.md), a cloud job that ran committed code. The agent downloads and prints the file, and cites it as (`<job>` `<file>`).
- An accounting value (a job's status, its hours, the budget used and left) comes from `run_job list`.

Sandbox runs only prove that code runs, and nobody cites their numbers.

## Program repository layout

A research program is one GitHub repository with this layout:

```
AGENDA.md            # the PI's questions, constraints, "what could embarrass us"
FINDINGS.md          # the lab's learnings and validated claims, one row each
studies/<slug>/
  STUDY.md           # the study card: question, hypotheses now, budget, data, first design
  NOTEBOOK.md        # one entry per test, add-only, with each test's job blocks
  VALIDATION.md      # optional: a claim, the untouched test, its decision rule, its job blocks
  RESULTS.md         # only after validation jobs: verdicts from verdicts.json
  *.py               # study code: entrypoint, exploration summary, validation analysis
  requirements.txt   # optional, installed by the training container
```

STUDY.md holds one fenced `budget` block in instance-hours. NOTEBOOK.md holds one entry per test, `## T<n>: <title>`, with its plan, its job blocks (info string `job <spec>`, a strict JSON body), and after the jobs end, what we saw, what we learned, and the next step. Nobody changes or deletes a pushed line of NOTEBOOK.md: a correction is a new line. Dead ends stay.

A row in FINDINGS.md has one of five statuses. `learning` comes from exploration tests and may be negative. `supported`, `not supported` and `inconclusive` come only from a validation run's `verdicts.json`. `retracted` keeps the row and links the reason. Nobody edits an old row. Templates for the Markdown files ship with the pack in [`research-intake/assets/templates/`](../harness/src/strandly/research/skills/research-intake/assets/templates/).

## Skills

The pack adds these skills. You ask in plain language, or name a skill to be explicit ("use research-intake on issue 12").

| Skill | Use it to | It produces |
|---|---|---|
| `research-intake` | Turn a research-question issue into a proposal: prior work, data licence, a first test design, and a budget estimate | One proposal comment on the issue |
| `research-triage` | Decide whether a question deserves a study: novelty, agenda fit, whether the budget can teach us something, cost, data licence, what could embarrass the PI | A verdict (`accept`, `defer`, `redirect`, `reject`, or `escalate`) with the alternative |
| `replicate` | Check a published number at the paper's scale: the authors' artifact as is, then a reimplementation from the paper | One comment: `Replicated`, `Partially replicated`, `Not replicated`, `Insufficient information`, or `Needs a study` |
| `study` | Run an accepted question as a study: tests within the budget, then a validation when the PI asks | A study PR with STUDY.md, NOTEBOOK.md, code, FINDINGS.md rows, and VALIDATION.md and RESULTS.md for a validated claim |
| `research-review` | Review a study PR with methods, statistics, reproducibility, and claims passes that grade doubt and the job record | One review, with findings tiered on whether a fix would change a learning or a verdict |
| `lab-brief` | Summarize merged studies and new papers in the lab's arXiv categories and venues | A brief file and a TL;DR, every item linked, learnings and validated rows named |
| `baseline-refresh` | Rerun the tests behind findings when a model, dataset, or library version they pin changes | A list of the affected studies, and one refresh branch per request that the `study` skill runs |
| `writeup` | Draft a report from merged findings | One PR that adds `writeups/<slug>.md`, every claim cited with its status |
| `lab-meeting` | Prepare the weekly lab meeting: decisions for the PI, study stages, FINDINGS.md changes, open questions | One comment on the program's "Lab meeting" issue, linked from the home channel when it is on |

The built-in skills stay available, so the same deployment can still review code with `code-review` or open a pull request with `implement`. Pack skill names never collide with built-in names. A collision fails the build instead of shadowing a skill.

Only `study` starts or stops a job. `research-review` reads the record with `run_job(action="list")`, which writes nothing. The other skills do not use `run_job`.

`research-review` grades doubt, not conformance with a plan. For each learning it asks which of its own choices the study varied (resolution or scale, parameters, seeds, method, model, analysis) and whether the learning survived. It checks the record: every job in `run_job list` appears in NOTEBOOK.md, no pushed NOTEBOOK.md line changed, and each job's commit holds its test's plan. VALIDATION.md declares its untouched input in one line, `Untouched: <arg> = <values>`, such as `Untouched: seed = 101, 102`. The review first checks that every validation job block uses only those values. It then compares them with that argument in every exploration job's arguments, and reads the code when the input is not a job argument. Its reproducibility pass reruns at sandbox scale with new seeds, one alternative choice the author did not make, and a planted defect. The review states one freeze line, computed in this order:

- `Freeze: approved at <SHA>`: the commit in the agent's own **Validation jobs** comment, approved by a maintainer, is an ancestor of the head. Since then, only RESULTS.md was added or edited and only lines were added to NOTEBOOK.md and FINDINGS.md.
- `Freeze: void at <SHA>`: that commit exists, but since then another file changed, a file was deleted, a NOTEBOOK.md or FINDINGS.md line changed or went away, or a file mode changed. The validation run is void. A new validation needs a new approval at the head and new validation jobs.
- `Freeze: not approved`: no such commit, and VALIDATION.md is in the PR. A missing approval is not a finding.
- `Freeze: none (exploration only)`: no such commit, and the study has no VALIDATION.md.

The skill posts its review as a comment and never submits an approving review, because only the PI approves a study or a validation. It runs its methods pass on the `outside` subagent model tier, a model family other than the default one. When the deployment configures no `outside` tier, that pass runs on `advanced`, and the review says so.

`replicate` picks its verdict from a table in its skill file, so each outcome has exactly one verdict. Only runs at the paper's scale decide. A reduced-scale run is reported as an exploratory probe and never changes the verdict. Two verdicts need no run at all. A claim with no number, or with no reported spread and no tolerance in the request, gets `Insufficient information`. A claim that no path can run at paper scale within the sandbox cap gets `Needs a study`, with the cost arithmetic. A paper without published code goes straight to the reimplementation, which then decides alone.

Each pack skill ships a `GOALS.md` with acceptance criteria for the goal-loop critic. For example, research-intake fails its goals when it cites a paper that no tool call returned.

## Run a study

The `study` skill carries one accepted question to a merge request. It works over several turns. Each wait is a check job, so no run stays alive to wait.

1. **Plan.** The agent writes STUDY.md with the question, the hypotheses, the budget and the first design, and NOTEBOOK.md with the T1 entry. The first design reserves at most about a quarter of the budget.
2. **Smoke test.** The agent runs the code in its sandbox at a tiny scale. That proves the scripts run. No number from it is cited.
3. **Approval.** The agent opens the study PR on branch `study/<slug>`, asks the PI for a review, and arms a check job on the PR. The PI's approving review approves STUDY.md and its budget.
4. **Exploration.** For each test, the agent pushes the plan and job blocks, then starts the jobs with `run_job`, so the record shows that the plan came first. When the jobs end, it adds what it saw and learned to the entry and posts one `**T<n>**` comment with the learning, the jobs and the budget used. It then designs the next test to try to break the current learning.
5. **Wrap-up.** When the question is answered or the budget cannot fund a useful test, the agent adds FINDINGS.md rows with status `learning`, each citing its tests and jobs. Its wrap-up comment lists the learnings and the budget used. The PI chooses: merge with these learnings, or ask for a validation of a named claim first.
6. **Review and merge.** The agent runs `research-review` on the PR and asks the PI to merge. It never approves or merges.

`run_job` checks the budget in code before each job starts. When a test would go past it, the agent asks the PI to raise the budget in STUDY.md and approve that commit.

## Validate a claim

A claim that leaves the lab needs a validation. When the PI asks for one, the agent writes VALIDATION.md: the claim, the tests behind it, the untouched test (new seeds, held-out data, another model, or another operating point that no exploration job used) with its `Untouched: <arg> = <values>` line, the decision rules, the analysis plan, and the job blocks.

The PI's approving review at the head commit that holds VALIDATION.md freezes it, its job specs and the study code. The agent starts every validation spec before any commit and posts a **Validation jobs** comment at that commit. After that, only RESULTS.md, NOTEBOOK.md (added lines) and FINDINGS.md change. Any other change, a deletion included, voids the validation run. When every job ends, the agent writes RESULTS.md from `verdicts.json` and adds FINDINGS.md rows with the verdict status: `supported`, `not supported` or `inconclusive`. A negative or inconclusive verdict merges like any other.

## Refresh a baseline

A finding holds for the versions its study pinned. When a model, a dataset, or a library changes, ask for a refresh, for example "use baseline-refresh: datasets 3.0.0 is out, for example-org/lab-program". The skill searches STUDY.md, NOTEBOOK.md, VALIDATION.md, `requirements.txt` and the code of every study for the pin. It collects the FINDINGS.md rows of each affected study's merged PR.

It lists the affected studies and refreshes one per request: the one you name, or the only one. A refresh is a copy of the study on the branch `study/<slug>-refresh-<version>`, with only the pin lines changed, no RESULTS.md, and NOTEBOOK.md cut to its header. Its STUDY.md starts with the line `Refresh of #<N> (<original slug>)`. The skill pushes the branch and hands it to the `study` skill in the same turn, with one line `Pin: <artifact> <old> -> <new>` per pin change. It opens no PR, requests no review, and arms no check. To refresh another study, ask again.

The `study` skill needs no new triage for a refresh. It plans one `R<n>: rerun of T<m>` entry per test that a finding cites, copies that test's job blocks with each pin change applied, and reruns the validation when the original has VALIDATION.md. Each R entry ends with the comparison and marks a learning that no longer holds `⚠ changed`. RESULTS.md gets a `## Refresh comparison` section for validated rows. New FINDINGS.md rows start `Refresh of <F ID>:`. Nobody edits an old row. Whether to retract the original finding is the PI's decision.

## Write up findings

`writeup` drafts a report from merged findings as one pull request that adds `writeups/<slug>.md`. Every claim cites its FINDINGS.md row, the row's evidence, and the study PR, and states the row's status. A `learning` reads as what the lab's tests showed, never as validated. A writeup adds no analysis: each number comes from FINDINGS.md, a study's RESULTS.md, or the NOTEBOOK.md entries a row cites.

Before the pull request opens, the `research-review/claims` pass traces every number to its source and flags a learning stated as validated. A claim the evidence does not support stays in the text with an inline `⚠ UNSUPPORTED` marker. The PI decides whether to remove it or rewrite it.

## Weekly lab meeting

`lab-meeting` writes the notes for the PI's weekly meeting, one comment per program repository. The notes list the decisions only the PI can make and the open study PRs with their stage. They also list the FINDINGS.md changes since the previous meeting and the open questions. The skill changes nothing else.

A study's stage is the first row that matches:

| Stage | When |
|---|---|
| `changes requested` | A maintainer's current decision requests changes |
| `ready to merge` | Every Ready-to-merge condition below holds |
| `results under review` | RESULTS.md is in the PR |
| `validation running` | The PR has a validation SHA: the commit in the agent's own **Validation jobs** comment, approved by a maintainer |
| `validation approved, jobs not started` | VALIDATION.md is in the PR and a current approval is at the head commit |
| `validation awaiting approval` | VALIDATION.md is in the PR |
| `exploring` | A current approval exists, at any commit |
| `awaiting approval` | None of the above |

Only maintainers, collaborators with the `admin` or `maintain` role, and the agent's own GitHub login move a stage. A review or comment by anyone else never counts. A maintainer's current decision is their latest review that approves, requests changes or was dismissed, as `run_job` counts it. A current approval is a current decision that approves. So a dismissal, or a newer review, replaces an older approval, and a study whose only approval was dismissed is `awaiting approval` again. A study is `ready to merge` when a current approval exists, the agent's own latest review at the head commit has the verdict `approve` and a freeze line, and no review thread is unresolved. `Freeze: approved at <SHA>` needs that SHA to be the validation SHA, and research-review's freeze command must print the same line. `Freeze: none (exploration only)` needs no VALIDATION.md in the PR. `Freeze: void at <SHA>` and `Freeze: not approved` never count.

For a `changes requested` study, the notes say that no new job starts until that maintainer approves again or the review is dismissed. For an `exploring` study, the notes quote the first line and the budget line of the agent's latest `**T<n>**` comment. The decisions for the PI are: approve again or dismiss the review for each `changes requested` study that should go on, approve each `awaiting approval` study and its budget, approve or decline each validation plan at its head commit, merge each `ready to merge` study, retract or keep each finding a refresh marks `⚠ changed`, review each writeup, and go or no-go on each open question. An open question finds its study through the line `Question: #<issue>` in STUDY.md.

Each meeting's window starts at the agent's previous notes comment on any issue titled "Lab meeting", open or closed. So a missed or extra meeting loses nothing, and closing the issue keeps the cutoff. The first meeting looks back 7 days. The notes state the cutoff and where it came from.

Ask for the weekly job in Slack, the portal, or a GitHub mention: "every Monday at 9:00 London time, run lab-meeting for example-org/lab-program". The agent's `schedule` tool then creates the job with this request:

```json
{"action": "create", "name": "Lab meeting", "skill": "lab-meeting",
 "prompt": "Run the weekly lab meeting for example-org/lab-program.",
 "when": "cron(0 9 ? * MON *)", "timezone": "Europe/London",
 "session_mode": "per-run", "notify": "none"}
```

Each run comments on the open issue titled "Lab meeting" in each program repository, and creates one when none is open. With `notify` set to `none`, the job has no fixed destination. When the [home channel](using-strands-factory.md#home-channel) is on, each run also posts one notification there, with a title and a link to each notes comment.

Like every recurring job, the lab meeting expires 90 days after it is created, changed, or resumed ([Schedule work](using-strands-factory.md#schedule-work)). Resume it on the portal's Schedules page, or ask the agent to.

## The data rule

The lab works on public, reproducible data whose licence allows the use, or on data the lab generates. The skills check each dataset's licence at its source. They refuse private data and personal data, and they suggest a public alternative.

## Enable the pack

Add the pack to the deployment's profile:

```json
"skill_packs": ["strandly.research:skills"]
```

The pack ships in the `strands-factory` wheel, so there is nothing else to install. [`infra/example-lab-profile.json`](../infra/example-lab-profile.json) is a complete example: it is the example profile from [Deploy your own](deploy.md) with a lab identity, a lab client command, the pack, and the lab persona. Deploy it as that page describes. List the program repositories in `identity.managed_repositories`, because the skills post only on repositories the deployment manages.

The pack also provides the lab persona, `strandly.research:persona`: a candid research colleague that replaces the Strands-specific persona text in the system prompt. A profile selects it with the `persona` key ([Extend it](deploy.md#extend-it)), as the example lab profile does. A profile without that key keeps the default persona.

## Check it locally

The agent runs only as a deployment. From a checkout, after `uv sync --locked --all-extras`, you can check the profile before you deploy.

List the skill catalog the profile selects. The output holds the built-in skills plus the pack skills:

```bash
STRANDLY_PROFILE=infra/example-lab-profile.json uv run --no-sync python -c \
  "from strandly.skills.loader import builtin_skills_dir; print(sorted(p.parent.name for p in builtin_skills_dir().glob('*/SKILL.md')))"
```

Build the lab's client CLI from the same profile:

```bash
uv run --no-sync strands-factory cli build --profile infra/example-lab-profile.json --out dist
pipx install ./dist/strandly_example_lab_client-*.whl
```

Once the deployment is up, sign in and hand it a question:

```bash
strandly-example-lab login
strandly-example-lab chat -p "Use research-intake on example-org/lab-program#1"
```

## Test it end to end

[`examples/lab-program/`](../examples/lab-program/) is an example program with one study that runs in minutes on one CPU. [Test the research lab](research-lab-testing.md) walks it from the local checks to a merged finding on a deployment.
