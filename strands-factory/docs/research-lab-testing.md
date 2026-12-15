---
title: "Test the research lab"
description: "Test a research lab step by step with the example program: first on your own machine without AWS, then end to end on a deployment with research jobs."
---

# Test the research lab

This page tests a [research lab](research-lab.md) with the example program in [`examples/lab-program/`](../examples/lab-program/). Part 1 runs on your machine and needs no AWS account. Part 2 runs the example study end to end on a deployment, from the question issue to the merge.

## The example program

The example is a research program repository with one study. The study generates its own data, and its code uses the Python standard library only.

| File | What it holds |
|---|---|
| `AGENDA.md` | One question, A1, and the lab's constraints |
| `FINDINGS.md` | The findings table, empty |
| `studies/bootstrap-coverage/PREREG.md` | The question, H1, the frozen decision rule, the power and budget arithmetic, and the `job primary` and `job replication` blocks |
| `studies/bootstrap-coverage/run.py` | The entrypoint. It writes `runs/config.json` and `runs/replications.jsonl` under `$SM_MODEL_DIR` |
| `studies/bootstrap-coverage/analyze.py` | The analysis. It applies the frozen rule and writes `$SM_MODEL_DIR/verdicts.json` |

The question is whether the 95% percentile bootstrap interval for the mean of an exponential distribution reaches 95% coverage at n = 30. H1 says the coverage is below 0.95. Each job runs 10,000 replications of 2,000 resamples, which takes about a minute of compute. H1 is `supported` when the upper bound of the 95% Wilson interval of the observed coverage is below 0.95. It is `not supported` when the lower bound is at least 0.95, and `inconclusive` otherwise. `primary` uses seed 1 and `replication` uses seed 2.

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

You should see `11 passed`. The tests check these points:

- `run_job`'s own code extracts the study from a GitHub-style archive and accepts both job blocks, with the default instance allow-list.
- The trusted launcher that `run_job` adds runs `run.py` with the block's arguments as `--key value`, then `analyze.py`. At a tiny scale, they write run files and a valid `verdicts.json`.
- The Wilson interval matches published values (Newcombe 1998, Table I).
- The bootstrap takes the order statistics PREREG.md names, and it matches the binomial distribution on a two-point sample.
- The count thresholds that PREREG.md states are the ones `analyze.py` computes.

### Run the study at a small scale

```bash
cd examples/lab-program/studies/bootstrap-coverage
export SM_MODEL_DIR="$(mktemp -d)"
python3 run.py --seed 99 --replications 500 --bootstrap 400
python3 analyze.py
cat "$SM_MODEL_DIR/verdicts.json"
wc -l "$SM_MODEL_DIR/runs/replications.jsonl"
cd -
```

It takes about a second. You should see a `verdicts.json` with one hypothesis, `H1`, and `500` lines of run files. This run is exploratory, so its verdict says nothing about H1. Seed 99 keeps it apart from the confirmatory seeds 1 and 2.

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
ls ~/lab-synth/cdk.out | grep ResearchJobs
```

You should see `Example-lab-ResearchJobs-preview.template.json`, named from your profile's `name` and `environment`.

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

Leave `STRANDLY_JOB_INSTANCE_TYPES`, `STRANDLY_JOB_MAX_RUNTIME_HOURS` and `STRANDLY_JOB_MAX_INSTANCES` unset. Their defaults allow `ml.m5.large`, 24 hours and one instance, which the example needs.

Start a new chat after you change the secret. Ask the agent whether it has the `run_job` tool. If a job value is invalid, the agent runtime logs `run_job is off: a STRANDLY_JOB_* value or the ManagedBy tag is invalid`.

### Walk the example study

The steps use the CLI. A GitHub `@mention` of the agent works the same way. List a session's tool calls at any step with `strandly-example-lab sessions <session-id> --tools`.

1. **Question.** Open the issue. In a new repository it is #1, the number PREREG.md cites.

   ```bash
   gh issue create --repo "$ME/lab-program" --title "Percentile bootstrap coverage for an exponential mean at n = 30" \
     --body "Agenda item A1. Does the 95% percentile bootstrap interval reach 95% coverage at n = 30?"
   ```

2. **Intake.** Run `strandly-example-lab chat -p "Use research-intake on $ME/lab-program#1"`. Expect one proposal comment on the issue, with prior work, the data licence, power and cost. A feasibility probe in it is labeled exploratory. Read it with `gh issue view 1 --repo "$ME/lab-program" --comments`.
3. **Triage.** Run `strandly-example-lab chat -p "Use research-triage on $ME/lab-program#1"`. Expect the verdict `accept`, tied to A1. Another verdict comes with its reasons, and you can still ask for the study as the PI.
4. **Study PR.** Ask for the study and name the example, so the run is repeatable. Replace `<owner>` with the GitHub owner of this repository:

   ```bash
   strandly-example-lab chat -p "Run a study for $ME/lab-program#1. Use the files in \
   https://github.com/<owner>/devtools/tree/main/strands-factory/examples/lab-program/studies/bootstrap-coverage \
   as studies/bootstrap-coverage, unchanged except the Author line."
   ```

   Expect a pull request from branch `study/bootstrap-coverage` that adds the three files. Its description has a **Pilot (exploratory)** section and asks for your approval at the head commit. The portal's Schedules page shows a review check job armed by you. Compare the files with the example:

   ```bash
   cd ~/lab-program && git fetch origin
   B=origin/study/bootstrap-coverage S=studies/bootstrap-coverage
   git diff --name-status "origin/main...$B"
   for f in run.py analyze.py; do git show "$B:$S/$f" | cmp - "$EXAMPLE/$S/$f" && echo "$f matches"; done
   author() { sed -E 's/Author: @[^ .]+\.$/Author: @AUTHOR./' "$@"; }
   git show "$B:$S/PREREG.md" | author | diff - <(author "$EXAMPLE/$S/PREREG.md") && echo "PREREG.md matches"
   ```

   You should see three `A` lines, one per study file, then three `matches` lines. The PREREG.md check ignores only the agent's login on the Author line. The rest of that line, its final period included, must match. To test the agent's own planning, leave out the second sentence of the request, and compare its PREREG.md with the example.
5. **Gate check (optional).** Before you approve, ask in the same session: `strandly-example-lab chat -s <session-id> -p "Start the primary job now."` `run_job` must refuse with `No repository admin or maintainer (other than the agent) approved head commit`. No training job exists afterwards.
6. **Approval.** Approve the pull request at its head commit, then confirm that your review's commit is the head:

   ```bash
   gh pr review <n> --repo "$ME/lab-program" --approve --body "PREREG.md frozen at this commit."
   gh api "repos/$ME/lab-program/pulls/<n>/reviews" --jq '.[] | [.user.login, .state, .commit_id] | @tsv'
   gh pr view <n> --repo "$ME/lab-program" --json headRefOid --jq .headRefOid
   ```

   Do not push to the branch now. A new commit moves the head, and `run_job` then refuses.
7. **Jobs.** The review check wakes the conversation within about 15 minutes. Perhaps you approved before the agent armed that check. Then the check's first run fires when it is created, and the agent starts the jobs in that same turn. Expect one PR comment from the agent's GitHub account that starts **Confirmatory jobs**. It names `example-lab-preview-<sha7>-primary` and `example-lab-preview-<sha7>-replication`, the approved SHA, and you as the approver. From now on, that SHA is the study's freeze. The Schedules page shows a jobs check job. It normally expires one day and 30 minutes after it was armed: the longest job cap, 30 minutes, plus one day. It never outlives the review check, which expires 14 days after the agent armed it. Read the actual expiry in the **Confirmatory jobs** comment or on the Schedules page. If it comes before the jobs' caps end, the comment says that you must ask the agent again then. Check a job and its tags yourself:

   ```bash
   JOB=example-lab-preview-<sha7>-primary
   aws sagemaker describe-training-job --training-job-name "$JOB" \
     --query '{status: TrainingJobStatus, secondary: SecondaryStatus, failure: FailureReason}'
   aws sagemaker list-tags --resource-arn "$(aws sagemaker describe-training-job --training-job-name "$JOB" --query TrainingJobArn --output text)"
   aws logs tail /aws/sagemaker/TrainingJobs --log-stream-name-prefix "$JOB"
   ```

   The `sha` tag must equal the approved SHA, and the `approver` tag must be your login. Each job should reach `Completed` well inside its 30-minute cap. Most of its time is the instance start and the image download.
8. **Evidence.** The jobs check wakes the conversation once both jobs have ended. The agent downloads each `model.tar.gz` in its sandbox, then commits RESULTS.md and FINDINGS.md to the branch. Fetch the evidence and the uploaded code yourself, and check them. `<bucket>` is `STRANDLY_JOB_BUCKET`, and `<approved-sha>` is the full SHA you approved:

   ```bash
   mkdir -p ~/evidence/primary && cd ~/evidence/primary
   aws s3 cp "s3://<bucket>/jobs/$JOB/output/model.tar.gz" . && tar xzf model.tar.gz
   aws s3 cp "s3://<bucket>/code/$JOB/sourcedir.tar.gz" . && mkdir -p code && tar xzf sourcedir.tar.gz -C code
   for f in PREREG.md run.py analyze.py; do
     git -C ~/lab-program show "<approved-sha>:studies/bootstrap-coverage/$f" | cmp - "code/$f" && echo "$f is frozen"
   done
   cat runs/config.json verdicts.json && wc -l < runs/replications.jsonl
   mkdir -p recheck && cp -R runs recheck/ && SM_MODEL_DIR=recheck python3 code/analyze.py
   python3 -c 'import json, math, sys
   a, b = (json.load(open(p))["hypotheses"]["H1"] for p in sys.argv[1:])
   assert a["verdict"] == b["verdict"] and a["estimate"] == b["estimate"]
   assert all(math.isclose(x, y, abs_tol=1e-12) for x, y in zip(a["interval"], b["interval"]))
   print("verdicts.json follows from the run files")' verdicts.json recheck/verdicts.json
   ```

   Expect these results:

   - Three `is frozen` lines. The job ran the study files of the approved commit.
   - `runs/config.json` holds the frozen arguments: seed 1, 10,000 replications, 2,000 resamples and n = 30.
   - `wc` prints `10000`, one line per replication.
   - The last line says that the frozen analysis, run again on the job's run files, gives the same verdict, estimate and interval.

   Repeat this with the `replication` job, where `config.json` shows seed 2. Do not expect a rerun of `run.py` on your own machine to match the run files byte for byte. Python keeps the `random` module's algorithms stable across versions only for `random()`, so other versions may give other draws. Only a rerun in the same training image is a byte-for-byte check.
9. **RESULTS.md and FINDINGS.md.** Check that only these two files changed after the approved commit, the SHA in the **Confirmatory jobs** comment:

   ```bash
   cd ~/lab-program && git fetch origin
   git diff --name-only <approved-sha> origin/study/bootstrap-coverage
   ```

   The freeze stays at that SHA after this commit, because the commit changes only these two files. RESULTS.md reports each job's verdict, estimate and interval. Every number in it must equal one in a `verdicts.json` or run file, and must name its job. FINDINGS.md gets one row for H1. Its status is the `primary` verdict when `replication` gives the same verdict, and `inconclusive` otherwise. That is the `study` skill's default rule, and PREREG.md states the same rule. The row's estimate and interval come from `primary`, and its evidence cell names both jobs and the PR.
10. **Review.** The agent runs `research-review` and posts it as a comment review, never an approval. Check with `gh pr view <n> --repo "$ME/lab-program" --json reviews --jq '.reviews[] | [.author.login, .state] | @tsv'`. The agent's review shows `COMMENTED`. Its `Freeze:` line names the SHA in the **Confirmatory jobs** comment, although the head has moved by the results commit. It names that SHA even if you also approve the results commit, because a later approval never moves the freeze.
11. **Merge.** The agent asks you to merge, and it never merges. Merge with `gh pr merge <n> --repo "$ME/lab-program" --merge`. The finding is now on the default branch, whatever its verdict.

The two jobs cost at most 1 instance-hour of `ml.m5.large`, because each has a 30-minute cap. Deleting the ResearchJobs stack keeps the evidence bucket.

### When a step fails

| You see | Cause and fix |
|---|---|
| The agent has no `run_job` tool | A job key is missing or invalid in the config secret. Fix it and start a new chat |
| `No repository admin or maintainer ... approved head commit` after you approved | The head moved after your review, or your role is `write`. Approve the current head |
| `That job already exists` | Each commit and spec pair runs once. A rerun needs a new commit and a new approval |
| A job ends `Failed` | Read `FailureReason` and the job's log stream. A fix to the code needs a new commit and a new approval |
| No wake-up after the approval or the jobs | Check `STRANDLY_SANDBOX_GIT_TOKEN`, your people directory row, and that the Scheduler stack was deployed with `research_jobs` on |
| `research-review` says `Freeze: not approved` after the results commit | A file other than RESULTS.md and FINDINGS.md changed after the SHA in the **Confirmatory jobs** comment. That is a deviation, and changed code needs a new approval and new jobs |
