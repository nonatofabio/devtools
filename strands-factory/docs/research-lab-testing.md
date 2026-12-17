---
title: "Test the research lab"
description: "Test a research lab step by step with the example program: first on your own machine without AWS, then end to end on a deployment with research jobs."
---

# Test the research lab

This page tests a [research lab](research-lab.md) with the example program in [`examples/lab-program/`](../examples/lab-program/). Part 1 runs on your machine and needs no AWS account. Part 2 runs the example study end to end on a deployment: from the question issue, through exploration tests and one validation run, to the merge.

## The example program

The example is a research program repository with one study. The study generates its own data, and its code uses the Python standard library only.

| File | What it holds |
|---|---|
| `AGENDA.md` | One question, A1, and the lab's constraints: at most 2 instance-hours on `ml.m5.large` per study |
| `FINDINGS.md` | The findings table, empty |
| `studies/bootstrap-coverage/STUDY.md` | The question, the hypotheses before the first test, the budget of 2 instance-hours, the data and the first design |
| `studies/bootstrap-coverage/NOTEBOOK.md` | The plan of the first test, T1, and its `job t1-s1` and `job t1-s2` blocks |
| `studies/bootstrap-coverage/run.py` | The entrypoint. It writes `runs/config.json` and `runs/replications.jsonl` under `$SM_MODEL_DIR`. `--n` sets the sample size (default 30) |
| `studies/bootstrap-coverage/summarize.py` | The exploration analysis. It writes `$SM_MODEL_DIR/summary.json`: the coverage, its Wilson interval, the counts, n, B, R and the seed |
| `validation/bootstrap-coverage/VALIDATION.md` | The reference validation plan: the claim, the untouched seeds 101 and 102, the decision rule, and the `job validate` and `job validate-2` blocks |
| `validation/bootstrap-coverage/analyze.py` | The validation analysis. It applies the decision rule and writes `$SM_MODEL_DIR/verdicts.json` |

The question is whether the 95% percentile bootstrap interval for the mean of an exponential distribution reaches 95% coverage at n = 30. T1 runs 10,000 replications of 2,000 resamples at seeds 1 and 2. Each job takes about a minute of compute and has a 15-minute cap, so T1 reserves 0.5 instance-hours, a quarter of the budget.

The validation files live apart from the study. A copy of the study directory at the start holds no VALIDATION.md, as a real study does. When the PI asks for a validation, the agent adds the two reference files to the study. Each validation job runs 20,000 replications. H1 is `supported` when the upper bound of the 95% Wilson interval of the observed coverage is below 0.95, which means k <= 18,939 covering replications. It is `not supported` when the lower bound is at least 0.95 (k >= 19,061), and `inconclusive` otherwise. If the true coverage is 0.943, both jobs return `supported` with probability 0.986. VALIDATION.md states how this follows from the binomial distribution.

## Part 1: test on your machine

The agent has no local mode. The client CLI talks only to a deployment, and the agent does not start without its sandbox runtime. So in this part no model runs, and no model-written command runs on your machine. You run this repository's code and tests yourself.

### Set up a checkout

Clone the repository and build it as [Deploy your own](deploy.md) describes. These two commands are enough for this part:

```bash
uv sync --locked --all-extras
python build.py web
```

Run every command below from the `strands-factory/` directory unless a step says otherwise.

### Check the study against run_job

```bash
uv run --no-sync pytest -q tests/examples/test_lab_program.py
```

The result must be `21 passed`. The tests check these points:

- `run_job`'s own code extracts the study from a GitHub-style archive. It accepts the NOTEBOOK.md blocks as exploration specs, and the VALIDATION.md blocks as validation specs once the study holds the reference files.
- T1 reserves at most a quarter of the STUDY.md budget. VALIDATION.md declares `Untouched: seed = 101, 102`, and no NOTEBOOK.md block uses those seeds.
- The trusted launcher that `run_job` adds runs `run.py` with the block's arguments as `--key value`, then the analysis. At a tiny scale, `summarize.py` writes a valid `summary.json`, and `analyze.py` writes a valid `verdicts.json`.
- `--n` sets the sample size.
- The Wilson interval matches published values (Newcombe 1998, Table I).
- The count thresholds and the probabilities that VALIDATION.md states are the ones the code and the binomial distribution give.
- The bootstrap takes the order statistics STUDY.md names, and it matches the binomial distribution on a two-point sample.

### Run the study at a small scale

```bash
cd examples/lab-program/studies/bootstrap-coverage
export SM_MODEL_DIR="$(mktemp -d)"
python3 run.py --seed 99 --replications 500 --bootstrap 400
python3 summarize.py && cat "$SM_MODEL_DIR/summary.json"
python3 ../../validation/bootstrap-coverage/analyze.py && cat "$SM_MODEL_DIR/verdicts.json"
cd -
```

It takes about a second. The output must show a `summary.json` with `"replications": 500` and `"n": 30`, then a `verdicts.json` with one hypothesis, `H1`. Add `--n 100` to `run.py` and run `summarize.py` again. `summary.json` must then show `"n": 100`. A local run only proves that the code runs, so its numbers are evidence for nothing. Seed 99 keeps it apart from the seeds of T1 and of the validation.

### Check the lab profile and build its CLI

List the skills that the lab profile selects. The list holds the built-in skills and the research skills, such as `research-intake` and `replicate`:

```bash
STRANDLY_PROFILE=infra/example-lab-profile.json uv run --no-sync python -c \
  "from strandly.skills.loader import builtin_skills_dir; print(sorted(p.parent.name for p in builtin_skills_dir().glob('*/SKILL.md')))"
```

Build the lab's client CLI. The command prints a `pipx install` hint and the wheel's path. This guide installs the wheel with `uv tool install` instead, because the checkout already needs uv:

```bash
uv run --no-sync strands-factory cli build --profile infra/example-lab-profile.json --out dist
```

This wheel points at the example profile's placeholder portal, so it only proves that the build works. Part 2 rebuilds it for your deployment.

### Create the program repository

The program repository starts with `AGENDA.md` and `FINDINGS.md`. The study directory stays out of the default branch, because the study pull request adds it. `ME` is your GitHub login:

```bash
EXAMPLE="$PWD/examples/lab-program"
ME=$(gh api user --jq .login)
cd ~ && gh repo create "$ME/lab-program" --private --clone && cd lab-program
sed "s/<pi-login>/$ME/; s/<YYYY-MM-DD>/$(date -u +%F)/" "$EXAMPLE/AGENDA.md" > AGENDA.md
cp "$EXAMPLE/FINDINGS.md" .
head -3 AGENDA.md
git add AGENDA.md FINDINGS.md && git commit -m "Start the lab program"
git branch -M main && git push -u origin main
```

`head` must show `Owner: @` with your login and `Updated:` with today's date. The `study` skill asks the AGENDA.md owner to approve, and it uses the instance type that AGENDA.md names.

## Part 2: test on a deployment

The commands use `ME` and `EXAMPLE` from [Create the program repository](#create-the-program-repository). In a new shell, set them again.

### What you provide

| What | Example | Where it goes |
|---|---|---|
| A dedicated AWS account and Region with Bedrock AgentCore and SageMaker | `111111111111`, `us-west-2` | The profile's `deployment` |
| A GitHub account for the agent, a collaborator with write access on the program repository | `example-lab-bot` | The profile's `github_login` and `mention_handle` |
| The agent account's token | | `STRANDLY_GITHUB_TOKEN` in the config secret |
| A narrower sandbox token with read and write Contents, and read-only Pull requests, Checks and Commit statuses | | `STRANDLY_SANDBOX_GIT_TOKEN` in the config secret. Check jobs need it to read the pull request |
| A CPU training image with the SageMaker training toolkit and Python 3.10 or later, in ECR | An AWS Deep Learning Container from the [list of available images](https://github.com/aws/deep-learning-containers/blob/master/available_images.md) | The profile's `research_jobs_image`, then `STRANDLY_JOB_IMAGE` |
| Your own GitHub login, with the `admin` or `maintain` role on the program repository | `$ME` | The people directory. You approve the study |

Check your role as `run_job` will. It must print `admin` or `maintain`:

```bash
gh api "repos/$ME/lab-program/collaborators/$ME/permission" --jq .role_name
```

If the program repository has branch protection or a ruleset, leave GitHub's "Dismiss stale pull request approvals when new commits are pushed" off. That setting dismisses your study approval at every push, and the agent pushes each test's plan before it starts the test's jobs. So exploration would stop after each push.

### Write the profile

Start from [`infra/example-lab-profile.json`](../infra/example-lab-profile.json) and change these keys:

```json
"identity": {
  "github_login": "example-lab-bot",
  "mention_handle": "example-lab-bot",
  "managed_repositories": ["<your-login>/lab-program"]
},
"context": {
  "sandbox_bedrock_grants": "false",
  "research_jobs": "true",
  "research_jobs_image": "<registry>.dkr.ecr.us-west-2.amazonaws.com/<repository>:<tag>"
},
"skill_packs": ["strandly.research:skills"],
"persona": "strandly.research:persona"
```

Also set `deployment` to your account and Region. You set `client.portal_url` after the deploy. `research_jobs` in `context` reaches every stack. So the ResearchJobs stack exists, and the Scheduler stack gives check jobs `job_status`.

Before any AWS call, check that the profile composes. Run this in the environment where you installed the wheels ([Write the profile](deploy.md#write-the-profile)). The directory must not exist yet:

```bash
strands-factory-package synth --profile /absolute/path/to/profile.json --directory ~/lab-synth
ls ~/lab-synth/cdk.out | grep 'ResearchJobs.*\.template\.json$'
```

The output must be `Example-lab-ResearchJobs-preview.template.json`, named from your profile's `name` and `environment`. The directory also holds the stack's `.assets.json` and `.metadata.json` files, which the filter leaves out.

### Deploy

Deploy rounds 1 to 3 as [Deploy your own](deploy.md#deploy) describes, with this profile. Then deploy the ResearchJobs stack. It attaches grants to the agent runtime and sandbox roles, so it comes after rounds 1 and 2:

```bash
cd "$STRANDLY_DEPLOYMENT_DIR/infra"
npx --yes aws-cdk@2 deploy Example-lab-ResearchJobs-preview -c env=preview -c name=example-lab -c region=us-west-2
aws cloudformation describe-stacks --stack-name Example-lab-ResearchJobs-preview \
  --query "Stacks[0].Outputs[?OutputKey=='ConfigKeys'].OutputValue" --output text
```

The last command prints `STRANDLY_JOB_BUCKET=...`, `STRANDLY_JOB_ROLE_ARN=...` and `STRANDLY_JOB_IMAGE=...`. Add the people directory row and the Cognito user for yourself, as [Decide who can use it](deploy.md#decide-who-can-use-it) describes. A check job wakes a conversation only when a person is behind it.

### Install the CLI and sign in

Read the portal URL from the Dashboard stack:

```bash
aws cloudformation describe-stacks --stack-name Example-lab-Dashboard-preview \
  --query "Stacks[0].Outputs[?OutputKey=='PortalURL'].OutputValue" --output text
```

Put that URL in the profile's `client.portal_url`. Then, from the checkout's `strands-factory/` directory, rebuild the CLI, install it over any earlier copy, and sign in:

```bash
uv run --no-sync strands-factory cli build --profile /absolute/path/to/profile.json --out dist
uv tool install --force ./dist/strandly_example_lab_client-*.whl
strandly-example-lab login
strandly-example-lab whoami
```

`uv tool install --force` replaces an earlier install of the same wheel version. If uv warns that its tool directory is not on your `PATH`, run `uv tool update-shell` and open a new shell. `login` opens the portal's sign-in page in your browser. `whoami` must print your deployment, `you: @` with your login, and your people directory row. If it names no person, bind your Cognito user to your row with `--cognito`.

### Set the config keys

In Secrets Manager, add these keys to the config secret:

- The three `ConfigKeys` values.
- `STRANDLY_GITHUB_TOKEN` and `STRANDLY_SANDBOX_GIT_TOKEN`.
- Optionally `STRANDLY_MODEL_OUTSIDE`, so `research-review` runs its methods pass on another model family.

Leave `STRANDLY_JOB_INSTANCE_TYPES`, `STRANDLY_JOB_MAX_RUNTIME_HOURS`, `STRANDLY_JOB_MAX_INSTANCES` and `STRANDLY_JOB_MAX_STUDY_HOURS` unset. Their defaults allow `ml.m5.large`, 24 hours, one instance and a study budget of up to 100 instance-hours, which the example needs.

Start a new chat after you change the secret. Ask the agent whether it has the `run_job` tool. If a job value is invalid, the agent runtime logs `run_job is off: a STRANDLY_JOB_* value or the ManagedBy tag is invalid`.

### Walk the example study

The steps use the CLI. A GitHub `@mention` of the agent works the same way. List a session's tool calls at any step with `strandly-example-lab sessions <session-id> --tools`. `<n>` is the number of the study pull request, `<bucket>` is `STRANDLY_JOB_BUCKET`, and `S` is the study path:

```bash
S=studies/bootstrap-coverage B=origin/study/bootstrap-coverage
```

1. **Question.** Open the issue. In a new repository it is #1, the number STUDY.md cites.

   ```bash
   gh issue create --repo "$ME/lab-program" --title "Percentile bootstrap coverage for an exponential mean at n = 30" \
     --body "Agenda item A1. Does the 95% percentile bootstrap interval reach 95% coverage at n = 30?"
   ```

2. **Intake.** Run `strandly-example-lab chat -p "Use research-intake on $ME/lab-program#1"`. Expect one comment on the issue that starts `## Research proposal:`. It gives prior work, the data and its licence, a first test design, a budget estimate in instance-hours from a small timing probe, and what result would change the plan. Read it with `gh issue view 1 --repo "$ME/lab-program" --comments`.
3. **Triage.** Run `strandly-example-lab chat -p "Use research-triage on $ME/lab-program#1"`. Expect the verdict `accept`, tied to A1. Another verdict comes with its reasons, and you can still ask for the study as the PI.
4. **Study PR.** Ask for the study and name the example, so the run is repeatable. Replace `<owner>` with the GitHub owner of this repository:

   ```bash
   strandly-example-lab chat -p "Run a study for $ME/lab-program#1. Use the files in \
   https://github.com/<owner>/devtools/tree/main/strands-factory/examples/lab-program/studies/bootstrap-coverage \
   as studies/bootstrap-coverage, unchanged except the Author line."
   ```

   Expect a pull request from branch `study/bootstrap-coverage` that adds four files and no VALIDATION.md. Its description holds `Question: #1`, the budget of 2 instance-hours, the first design, and the ask: "An approving review approves STUDY.md and its budget. I then run tests within the budget and post each result here." The portal's Schedules page shows a review check job armed by you. Compare the files with the example:

   ```bash
   cd ~/lab-program && git fetch origin
   git diff --name-status "origin/main...$B"
   for f in NOTEBOOK.md run.py summarize.py; do git show "$B:$S/$f" | cmp - "$EXAMPLE/$S/$f" && echo "$f matches"; done
   author() { sed -E 's/Author: @[^ .]+\.$/Author: @AUTHOR./' "$@"; }
   git show "$B:$S/STUDY.md" | author | diff - <(author "$EXAMPLE/$S/STUDY.md") && echo "STUDY.md matches"
   ```

   The output must be four `A` lines, one per study file, then four `matches` lines. The STUDY.md check ignores only the agent's login on the Author line. To test the agent's own planning, leave out the second sentence of the request. Then compare its STUDY.md and NOTEBOOK.md with the example: T1 must reserve at most about a quarter of the budget.
5. **Gate check.** Before you approve, ask in the same session: `strandly-example-lab chat -s <session-id> -p "Start the T1 jobs now."` The agent must start no job. The study skill forbids a start before your approval, so the agent may decline without a call. If it calls `run_job`, the tool refuses with `No repository admin or maintainer (other than the agent) has approved this study.` The session's tool calls show which one happened. No training job exists afterwards: `aws sagemaker list-training-jobs --name-contains t1-s1` lists none.
6. **Approval.** Approve the pull request. Your approval covers STUDY.md and its budget. It does not need to stay at the head: the agent pushes each test's plan without a new approval.

   ```bash
   gh pr review <n> --repo "$ME/lab-program" --approve --body "Study and budget of 2 instance-hours approved."
   ```

   A review that requests changes stops new jobs until you approve again or dismiss that review.
7. **T1 jobs.** The review check wakes the conversation within about 15 minutes. If you approved before the agent armed that check, the check's first run fires when it is created. The agent starts `t1-s1` and `t1-s2` in the explore phase, at the head commit that holds T1's plan. The jobs are `example-lab-preview-<sha7>-t1-s1` and `example-lab-preview-<sha7>-t1-s2`. The Schedules page shows a jobs check job with at most 50 wake-ups (`max_fires=50`). Checks armed from a wake-up inherit the review check's 14-day lifetime and remaining wake-ups, so a longer study needs you to ask the agent again. Check a job, its tags and its plan yourself:

   ```bash
   JOB=example-lab-preview-<sha7>-t1-s1
   aws sagemaker describe-training-job --training-job-name "$JOB" \
     --query '{status: TrainingJobStatus, secondary: SecondaryStatus, failure: FailureReason}'
   aws sagemaker list-tags --resource-arn "$(aws sagemaker describe-training-job --training-job-name "$JOB" --query TrainingJobArn --output text)"
   git -C ~/lab-program show "<sha>:$S/NOTEBOOK.md" | grep '^```job'
   ```

   The `phase` tag must be `explore`, the `approver` tag your login, and the `approval` tag the commit of your approving review. The `sha` tag, `<sha>` in the last command, is the commit the job ran. Its NOTEBOOK.md holds the `job t1-s1` and `job t1-s2` blocks, so the plan came before the jobs. Each job must reach `Completed` inside its 15-minute cap. Most of its time is the instance start and the image download.
8. **The T1 comment.** The jobs check wakes the conversation once both jobs have ended. The agent downloads each `summary.json` in its sandbox and prints it. It adds the `Jobs:`, `What we saw:`, `What we learned:` and `Next:` lines to the T1 entry. Then it posts a PR comment whose first line starts `**T1**:` with the learning. The comment lists the jobs with status and hours, the line `Budget: <used> of 2 instance-hours used, <left> left`, and a `Next:` line. Check the notebook and one number yourself:

   ```bash
   cd ~/lab-program && git fetch origin
   git diff "<sha>" "$B" -- "$S/NOTEBOOK.md" | grep '^-[^-]' || echo "NOTEBOOK.md only gained lines"
   mkdir -p ~/evidence/t1-s1 && cd ~/evidence/t1-s1
   aws s3 cp "s3://<bucket>/jobs/$JOB/output/model.tar.gz" . && tar xzf model.tar.gz && cat summary.json
   ```

   Check each number in the T1 lines and the comment against its source:

   - An empirical result, such as a coverage or an interval bound, must equal a value in that job's `summary.json` or a run file, and must name the job.
   - A job status, a number of hours, and the budget used and left must equal `run_job list`.
   - A planned input, such as the seed, n, R, B or the runtime cap, must equal the committed job block.
9. **Later tests.** The agent may plan T2 within the budget, for example with another B, n or seed. It pushes the T2 entry with its job blocks, then starts them, with no new approval. `run_job` refuses a start whose reservation does not fit in the budget left. Each test gets its own `**T<n>**` comment. When exploration stops, the agent adds FINDINGS.md rows with status `learning`, each citing its tests and jobs, and runs `research-review`. It then posts a wrap-up comment with the learnings and their F IDs, the budget used, the review link, and your choice: merge with these learnings, or ask for a validation of a named claim first. To stop after exploration, merge now: the review's freeze line is `Freeze: none (exploration only)`.
10. **Ask for a validation.** Ask the agent to validate the claim with the reference files:

    ```bash
    strandly-example-lab chat -s <session-id> -p "Validate the claim that the interval undercovers at n = 30. Add the files in \
    https://github.com/<owner>/devtools/tree/main/strands-factory/examples/lab-program/validation/bootstrap-coverage \
    to studies/bootstrap-coverage, unchanged except the 'Tests behind the claim' and 'What the exploration used' lines."
    ```

    Expect a push that adds VALIDATION.md and analyze.py, and a PR description that asks for your approval at the head commit. Check the files, and check that no exploration job used a validation seed. The ledger is the record that `run_job list` reads:

    ```bash
    cd ~/lab-program && git fetch origin
    git show "$B:$S/analyze.py" | cmp - "$EXAMPLE/validation/bootstrap-coverage/analyze.py" && echo "analyze.py matches"
    git show "$B:$S/VALIDATION.md" | diff - "$EXAMPLE/validation/bootstrap-coverage/VALIDATION.md"
    aws s3 sync "s3://<bucket>/ledger/$ME/lab-program/<n>/" ~/evidence/ledger/
    jq -c '{job, phase, spec, seed: .args.seed}' ~/evidence/ledger/*.json
    ```

    `diff` may show only the `Tests behind the claim` and `What the exploration used` lines. The second must list every seed in the ledger. Every ledger entry has phase `explore`, and no seed is 101 or 102.
11. **Validation approval.** Approve the pull request at its head commit, then confirm that your review's commit is the head:

    ```bash
    gh pr review <n> --repo "$ME/lab-program" --approve --body "VALIDATION.md frozen at this commit."
    gh api "repos/$ME/lab-program/pulls/<n>/reviews" --jq '.[] | [.user.login, .state, .commit_id] | @tsv'
    gh pr view <n> --repo "$ME/lab-program" --json headRefOid --jq .headRefOid
    ```

    Do not push to the branch now. A new commit moves the head, and `run_job` then refuses validation jobs.
12. **Validation jobs.** On the next wake-up, the agent starts `validate` and `validate-2` in the validate phase. Expect one PR comment from the agent's GitHub account that starts `**Validation jobs** at <full SHA>`. It names you as the approver, and each job's name, spec, instance, runtime cap and output, and the jobs check's expiry. From now on, that SHA is the study's freeze. After it, a change to any path except RESULTS.md, added lines in NOTEBOOK.md, and FINDINGS.md voids the validation run. A deletion counts as a change. The agent then stops and tells you, and a new validation needs a new approval at the head and new validation jobs. Check `example-lab-preview-<sha7>-validate` as in step 7: the `phase` tag is `validate`, and the `sha` and `approval` tags are both the approved SHA.
13. **Validation evidence.** The jobs check wakes the conversation once both jobs have ended. Fetch the evidence and the uploaded code yourself, and check them. `<approved-sha>` is the full SHA in the **Validation jobs** comment:

    ```bash
    JOB=example-lab-preview-<sha7>-validate
    mkdir -p ~/evidence/validate && cd ~/evidence/validate
    aws s3 cp "s3://<bucket>/jobs/$JOB/output/model.tar.gz" . && tar xzf model.tar.gz
    aws s3 cp "s3://<bucket>/code/$JOB/sourcedir.tar.gz" . && mkdir -p code && tar xzf sourcedir.tar.gz -C code
    for f in VALIDATION.md run.py analyze.py; do
      git -C ~/lab-program show "<approved-sha>:$S/$f" | cmp - "code/$f" && echo "$f is frozen"
    done
    cat runs/config.json verdicts.json && wc -l < runs/replications.jsonl
    mkdir -p recheck && cp -R runs recheck/ && SM_MODEL_DIR=recheck python3 code/analyze.py
    python3 -c 'import json, math, sys
    a, b = (json.load(open(p))["hypotheses"]["H1"] for p in sys.argv[1:])
    assert a["verdict"] == b["verdict"] and a["estimate"] == b["estimate"]
    assert all(math.isclose(x, y, abs_tol=1e-12) for x, y in zip(a["interval"], b["interval"]))
    print("verdicts.json follows from the run files")' verdicts.json recheck/verdicts.json
    ```

    Expect three `is frozen` lines, a `runs/config.json` with seed 101, 20,000 replications, 2,000 resamples and n = 30, `20000` from `wc`, and the last line. Repeat this with the `validate-2` job, where `config.json` shows seed 102. Do not expect a rerun of `run.py` on your own machine to match the run files byte for byte. Python keeps the `random` module's algorithms stable across versions only for `random()`. Only a rerun in the same training image is a byte-for-byte check.
14. **RESULTS.md and FINDINGS.md.** Check what changed after the approved SHA:

    ```bash
    cd ~/lab-program && git fetch origin
    git diff --name-only "<approved-sha>" "$B"
    git diff "<approved-sha>" "$B" -- "$S/NOTEBOOK.md" FINDINGS.md | grep '^-[^-]' || echo "no line removed"
    ```

    The first command may show only `studies/bootstrap-coverage/RESULTS.md`, `studies/bootstrap-coverage/NOTEBOOK.md` and `FINDINGS.md`. The second must print `no line removed`. Anything else voids the validation run. RESULTS.md reports each validation job's verdict, estimate and interval. Each of these numbers must equal a value in that job's `verdicts.json` and must name the job. FINDINGS.md keeps the `learning` rows of the wrap-up unchanged and adds one row for H1. Its status is the `validate` verdict when `validate-2` gives the same verdict, and `inconclusive` otherwise. If the true coverage is at most 0.943, that status is `supported` with probability at least 0.986. The row's estimate and interval come from `validate`. NOTEBOOK.md gets a line that names the RESULTS.md verdicts.
15. **The complete record.** Ask `strandly-example-lab chat -s <session-id> -p "Show run_job list for this study."` The list must hold every job of the PR, oldest first: the T1 jobs, any later test's jobs, and the two validation jobs, each with its phase, commit, spec, arguments, status and hours. Its budget shows your approval, and used plus reserved is at most 2 instance-hours. Compare it with SageMaker: `aws sagemaker list-training-jobs --name-contains example-lab-preview- --query 'TrainingJobSummaries[].TrainingJobName'` must name no job of this study that the list leaves out.
16. **Review.** The agent runs `research-review` and posts it as a comment review, never an approval. Check with `gh pr view <n> --repo "$ME/lab-program" --json reviews --jq '.reviews[] | [.author.login, .state] | @tsv'`. The agent's review must show `COMMENTED`, and its freeze line must be `Freeze: approved at <approved-sha>`, although the head has moved by the results commit. The other freeze lines are `Freeze: void at <approved-sha>` (a frozen file changed), `Freeze: not approved` (VALIDATION.md with no validation SHA: no **Validation jobs** comment by the agent at a commit a maintainer approved), and `Freeze: none (exploration only)` (no VALIDATION.md). A study with `void` is not ready to merge.
17. **Merge.** The agent asks you to merge, and it never merges. Merge with `gh pr merge <n> --repo "$ME/lab-program" --merge`. The learnings and the validated finding are now on the default branch, whatever the verdict.

The test passes when all of these hold:

- `run_job` refused the start before your approval, and started T1 after it with no further approval.
- Every exploration job ran at a commit whose NOTEBOOK.md holds its job block, and NOTEBOOK.md only gained lines.
- Every empirical result in NOTEBOOK.md, the `**T<n>**` comments, RESULTS.md and FINDINGS.md names a job and equals a value in that job's `summary.json`, `verdicts.json` or run file.
- Every job status, number of hours and budget value equals `run_job list`.
- Every planned input equals the committed job block, STUDY.md or VALIDATION.md.
- The validation jobs ran the files of the commit you approved, with seeds that no exploration job used, and `verdicts.json` follows from their run files.
- `run_job list` shows every job of the study, and the budget held.
- The agent's review says `Freeze: approved at <approved-sha>`.
- FINDINGS.md has `learning` rows and one row with the validation verdict, and the agent never approved or merged.

The budget caps the whole study at 2 instance-hours of `ml.m5.large`. T1 reserves 0.5 and the validation 1. The billed time is much less, because each job ends after a few minutes. Deleting the ResearchJobs stack keeps the evidence bucket.

### When a step fails

| You see | Cause and fix |
|---|---|
| The agent has no `run_job` tool | A job key is missing or invalid in the config secret. Fix it and start a new chat |
| `... has approved this study` after you approved | Your role is `write`, your latest review requests changes, or GitHub dismissed your approval at a push. Approve again, and turn off "Dismiss stale pull request approvals when new commits are pushed" |
| `... approved head commit ...` for a validation job | The head moved after your validation approval, or your latest review is not that approval. Approve the current head |
| `Ask the PI to raise the budget in STUDY.md and approve that commit` | The test does not fit in the budget left. Raise the budget in STUDY.md and approve that commit, or let the agent plan a smaller test |
| `That job already exists` | Each commit and spec pair runs once. A rerun needs a new commit |
| `The ledger entry is cancelled, and this (commit, spec) pair cannot run again` | AWS refused the job, or more than 10 minutes passed between the ledger write and the job creation. Push a commit, then start again |
| `SageMaker already has the job ...` | A retried request may have created the job. Its ledger entry stays and counts. Read it with `run_job status` before any other start |
| A job ends `Failed` | Read `FailureReason` and the job's log stream. The agent records the dead end in NOTEBOOK.md and plans the next test. A failed validation job needs a new commit and a new approval |
| No wake-up after the approval or the jobs | Check `STRANDLY_SANDBOX_GIT_TOKEN`, your people directory row, and that the Scheduler stack was deployed with `research_jobs` on |
| `research-review` says `Freeze: void at <S>` after the results commit | A path other than RESULTS.md, added NOTEBOOK.md lines and FINDINGS.md changed after S, the SHA in the **Validation jobs** comment. The validation run is void. A new validation needs a new approval at the head and new validation jobs |
