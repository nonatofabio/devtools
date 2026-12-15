---
title: "Research lab"
description: "Run a Strands Factory deployment as an applied-science lab: GitHub as the lab, the program repository layout, the research skill pack, and how to enable and check it."
---

# Research lab

A research lab is a Strands Factory deployment that selects the research skill pack, `strandly.research`. The pack's skills serve a principal investigator (PI) and their team. They scope research questions, decide which ones deserve a study, run preregistered studies, replicate published claims, review studies, and write a research brief. They keep exploratory work apart from confirmatory evidence. Every surface works as before: the portal, the CLI, Slack, GitHub `@mentions`, and schedules.

## GitHub is the lab

The lab keeps GitHub as its substrate. Each lab concept maps to a GitHub object.

| Lab concept | GitHub object |
|---|---|
| Research program | One repository |
| Research question | An issue in that repository |
| Study | A pull request that adds `studies/<slug>/` |
| Frozen plan and budget | A maintainer's approving review at the pull request's head commit |
| Accepted finding | A merge. Negative results merge too |

The PI is a maintainer of the program repository. The PI's approval is the gate for confirmatory work. Anything the agent runs in its sandbox is exploratory, and the agent labels it so wherever it appears. Only the `study` skill's [research jobs](research-jobs.md) are confirmatory, and they start only after the PI's approval.

## Program repository layout

A research program is one GitHub repository with this layout:

```
AGENDA.md          # the PI's questions, priorities, constraints, "what could embarrass us"
FINDINGS.md        # one row per claim: status, effect, interval, evidence link, study PR
studies/<slug>/
  PREREG.md        # question, hypotheses, frozen decision rules, analysis plan, job specs
  RESULTS.md       # written only from verdicts.json and run files, after the confirmatory job
  *.py             # study code: entrypoint and analysis
  requirements.txt # optional, installed by the training container
```

A claim in FINDINGS.md has one of four statuses: `supported`, `not supported`, `inconclusive`, or `retracted`. Templates for all four Markdown files ship with the pack in [`research-intake/assets/templates/`](../harness/src/strandly/research/skills/research-intake/assets/templates/).

A study's PREREG.md holds one fenced block per job spec, with the info string `job <spec>`, such as `job primary`. The body is strict JSON. It names the entrypoint, the analysis script, the arguments, the instance type and count, and the maximum runtime. The PI's approval freezes every spec in the file.

## Skills

The pack adds these skills. You ask in plain language, or name a skill to be explicit ("use research-intake on issue 12").

| Skill | Use it to | It produces |
|---|---|---|
| `research-intake` | Turn a research-question issue into a proposal: prior work, data licence, an exploratory feasibility probe, power and cost | One proposal comment on the issue |
| `research-triage` | Decide whether a question deserves a study: novelty, agenda fit, feasibility, power, cost, data licence, what could embarrass the PI | A verdict (`accept`, `defer`, `redirect`, `reject`, or `escalate`) with the alternative |
| `replicate` | Check a published number at the paper's scale: the authors' artifact as is, then a reimplementation from the paper | One comment: `Replicated`, `Partially replicated`, `Not replicated`, `Insufficient information`, or `Needs a preregistered study` |
| `study` | Run an accepted question as a preregistered study, from PREREG.md to the merge request | A study PR with PREREG.md, code, RESULTS.md, and FINDINGS.md rows from the confirmatory jobs |
| `research-review` | Review a study PR with methods, statistics, reproducibility, and claims passes | One review, with findings tiered on whether a fix would change a conclusion |
| `lab-brief` | Summarize merged studies and new papers in the lab's arXiv categories and venues | A brief file and a TL;DR, every item linked |
| `baseline-refresh` | Re-run the studies behind findings when a model, dataset, or library version they pin changes | A list of the affected studies, and one refresh branch per request that the `study` skill runs |
| `writeup` | Draft a report from merged findings | One PR that adds `writeups/<slug>.md`, every claim cited |
| `lab-meeting` | Prepare the weekly lab meeting: decisions for the PI, study stages, FINDINGS.md changes, open questions | One comment on the program's "Lab meeting" issue, linked from the home channel when it is on |

The built-in skills stay available, so the same deployment can still review code with `code-review` or open a pull request with `implement`. Pack skill names never collide with built-in names. A collision fails the build instead of shadowing a skill.

`research-review` runs its methods pass on the `outside` subagent model tier, a model family other than the default one. When the deployment configures no `outside` tier, that pass runs on `advanced`, and the review says so.

`research-review` finds the freeze, the commit the confirmatory jobs ran at. Once the agent has posted its **Confirmatory jobs** comment, the freeze is the commit that comment names. Before that, it is the head. The commit counts only if a maintainer approved it and only the study's RESULTS.md and FINDINGS.md changed since. So the freeze survives the results commit, and a later approval never moves it. `research-review` also works before the PI approves a study. It then reviews PREREG.md at the pull request's head as a proposed plan and reports `Freeze: not approved`. A missing approval is not a finding. The skill posts its review as a comment and never submits an approving review, because only the PI's approval freezes a study.

`replicate` picks its verdict from a table in its skill file, so each outcome has exactly one verdict. Only runs at the paper's scale decide. A reduced-scale run is reported as an exploratory probe and never changes the verdict. Two verdicts need no run at all. A claim with no number, or with no reported spread and no tolerance in the request, gets `Insufficient information`. A claim that no path can run at paper scale within the sandbox cap gets `Needs a preregistered study`, with the cost arithmetic. A paper without published code goes straight to the reimplementation, which then decides alone.

Each pack skill ships a `GOALS.md` with acceptance criteria for the goal-loop critic. For example, research-intake fails its goals when it cites a paper that no tool call returned.

## Run a study

The `study` skill carries one accepted question to a merge request. It works over several turns. Each wait is a check job, so no run stays alive to wait.

1. **Plan and code.** The agent writes `studies/<slug>/PREREG.md` from the template, with one decision rule per hypothesis and a `job primary` block. It writes the entrypoint and the analysis script.
2. **Pilot.** The agent runs a small exploratory pilot in its sandbox to size the study. Pilot numbers go in the PR description, never in RESULTS.md or FINDINGS.md.
3. **Approval.** The agent opens the study PR on branch `study/<slug>`, asks the PI for a review, and arms a check job on the PR.
4. **Jobs.** When the PI approves the head commit, the agent starts every job spec with `run_job` before any new commit. It arms a check job that calls `job_status`, then posts one comment that names each job.
5. **Results.** When every job has ended, the agent downloads each job's `model.tar.gz` in the sandbox. It writes RESULTS.md and one FINDINGS.md row per hypothesis from `verdicts.json` and the run files only.
6. **Review and merge.** The agent runs `research-review` on the PR and asks the PI to merge. It never approves or merges.

After the approval, only RESULTS.md and FINDINGS.md may change. Any other change is a deviation that RESULTS.md records. A change to the plan or the code needs a new approval and new jobs, because each commit and spec pair runs once. A negative or inconclusive result gets its FINDINGS.md row and merges like any other.

RESULTS.md reports every job spec's verdict. By default, a FINDINGS.md status is the verdict every spec gives, and `inconclusive` when the specs disagree. The estimate and interval come from `primary`. A PREREG.md can freeze another rule for combining the specs. Only the hypotheses PREREG.md registers count. A `verdicts.json` that is missing, malformed or holds other hypotheses gives no verdict, and no FINDINGS.md row is added for an unregistered hypothesis.

The check that waits for the jobs lasts as long as the longest job's runtime cap plus one day, at most 14 days. So the skill refuses a job block whose runtime cap is above 13 days. When a check fires as soon as it is armed, for example because the PI already approved, the agent handles the event in the same turn.

A refresh study arrives from `baseline-refresh` as a pushed branch with no pull request. It needs no triage, because its original study was accepted. Its PREREG.md starts with `Refresh of #<N> (<original slug>)`. The agent checks that it differs from the original only in version pins, runs the pilot, and then opens the pull request. An early approval never skips the pilot. Its RESULTS.md gets a `## Refresh comparison` section that marks each changed status `⚠ changed`. Old FINDINGS.md rows never change: a refresh adds new rows that name the old ones.

The skill needs the `run_job` tool and check jobs, as [Research jobs](research-jobs.md) describes. Without `run_job`, the agent stops after it opens the PR and says so.

## Refresh a baseline

A finding holds for the versions its study pinned. When a model, a dataset, or a library changes, ask for a refresh, for example "use baseline-refresh: datasets 3.0.0 is out, for example-org/lab-program". The skill searches every study for the pin and collects the findings that rest on each affected study.

It lists the affected studies and refreshes one per request: the one you name, or the only one. A refresh is a copy of the study with only the pin lines changed, on the branch `study/<slug>-refresh-<version>`. Its PREREG.md starts with the line `Refresh of #<N> (<original slug>)`. The skill pushes the branch and hands it to the `study` skill in the same turn. It opens no PR, requests no review, and arms no check. To refresh another study, ask again.

The `study` skill runs the refresh from its pilot step, with no new triage. It then opens the PR and requests the PI's review. The PI approves, the jobs run, and the results land in RESULTS.md and FINDINGS.md. RESULTS.md gets a `## Refresh comparison` section with each hypothesis, its original row and its new verdict. A changed status is marked `⚠ changed`. The new FINDINGS.md rows name the original rows. Nobody edits an old row. Whether to retract the original finding is the PI's decision.

## Write up findings

`writeup` drafts a report from merged findings as one pull request that adds `writeups/<slug>.md`. Every claim cites its FINDINGS.md row, the row's evidence, and the study PR. A writeup adds no analysis: each number comes from FINDINGS.md or a study's RESULTS.md.

Before the pull request opens, the `research-review/claims` pass traces every number to its source. A claim the evidence does not support stays in the text with an inline `⚠ UNSUPPORTED` marker. The PI decides whether to remove it or rewrite it.

## Weekly lab meeting

`lab-meeting` writes the notes for the PI's weekly meeting, one comment per program repository. The notes list the decisions only the PI can make and the open study PRs with their stage. They also list the FINDINGS.md changes since the previous meeting and the open questions. The skill changes nothing else.

A study's stage is `awaiting approval`, `approved, jobs not started`, `jobs running`, `results under review`, or `ready to merge`. Three stages trust only maintainers and the agent's own GitHub login:

- `approved, jobs not started` needs an approval at the head commit by a maintainer, a collaborator with the `admin` or `maintain` role.
- `jobs running` needs a **Confirmatory jobs** comment by the agent's own GitHub login. The commit it names must have a maintainer's approval.
- `ready to merge` needs the agent's own review at the head commit, with the verdict `approve` and a `Freeze:` line. The freeze must be the commit the **Confirmatory jobs** comment names. Only `studies/<slug>/RESULTS.md` and `FINDINGS.md` may have changed after it. No review thread may be unresolved, and no maintainer's latest review may request changes.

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
