---
title: "Research jobs"
description: "Run a study's tests as SageMaker training jobs within a budget that a maintainer approves once, record every job, and run validation jobs only at an approved head commit."
---

# Research jobs

A research program keeps its studies in a GitHub repository. Each study is a pull request (PR). The study's `STUDY.md` file gives the question and a budget in instance-hours. Its `NOTEBOOK.md` file holds one entry per test, with the job blocks of that test. An optional `VALIDATION.md` file holds a claim, the test that checks it, and the job blocks of that test. The `run_job` tool runs those jobs as Amazon SageMaker training jobs, and it records every job in a ledger. The agent decides what to ask for, the sandbox proves that the code runs, and the training job measures.

A maintainer's approving review of the study PR approves the study and its budget. The agent then runs tests within the budget, one after another, without a new approval for each job. A job of a validation needs an approval at the exact head commit.

## What the tool does

`run_job` has four actions.

| Action | Input | What it does |
|---|---|---|
| `start` | `pr_url`, `study`, `spec`, `phase` (`explore` or `validate`, default `explore`) | Checks the approval and the budget, reads the job spec, records the job, uploads the study code, and creates the training job |
| `status` | `job` | Returns the job's status, secondary status, failure reason, end time and output location |
| `stop` | `job` | Stops the job |
| `list` | `pr_url`, optional `study` | Returns every job of the PR from the ledger, and the study's budget when `study` is given. It writes nothing |

Only the top agent gets the tool. A subagent never gets it, even when its role lists it. The tool exists only when GitHub is on and the job configuration below is present and valid.

The model's input names a PR, a study directory, a spec name and a phase. Every value that matters for security comes from GitHub's answers, from the ledger or from configuration. The head commit, the approver, the approved commit, the budget and the job spec come from GitHub. The hours that the study used come from the ledger and SageMaker. The role, the bucket, the image and the caps come from configuration.

`start` works in this order:

1. It parses the PR URL. The repository must be one the deployment manages, the same check `use_github` applies to writes. The phase must be `explore` or `validate`, and the spec name must be given.
2. It reads the PR. The PR must be open. The tool takes the PR's head commit (SHA).
3. It finds the approval for the phase (see [The approval rule](#the-approval-rule)). The approved commit is the **approval**.
4. It reads the budget from `<study>/STUDY.md` at the approval (see [The budget](#the-budget)).
5. It downloads the repository archive at the head SHA and keeps only the study directory.
6. It reads the `job <spec>` block from the phase's plan file and checks every field against the caps. The plan file is `NOTEBOOK.md` for `explore` and `VALIDATION.md` for `validate`.
7. It counts the study's hours in the ledger. If the hours used, the hours reserved and this job's reservation together exceed the budget, it refuses.
8. Right before the first write, it reads the reviews and the reviewers' roles again, then the PR last. The approver and the approval must be the same, and the PR must still be open in the same repository at the same SHA. Otherwise nothing is written. See [The race boundary](#the-race-boundary) for what this final read catches.
9. It writes the job's ledger entry. Then it counts the entries and the hours again, with the new entry included. If another start took the rest of the budget in the meantime, or the PR now has more than 1,000 entries, it cancels the entry and refuses.
10. It adds a trusted launcher, `strandly_job.py`, and uploads the archive to the evidence bucket with `IfNoneMatch="*"`. So the code a job ran is never replaced. If the archive exists already, the tool cancels the entry and refuses because the job exists.
11. If more than 10 minutes passed after it wrote the ledger entry, it cancels the entry and refuses.
12. It creates the training job and returns the job name, SHA, phase, spec, approver, approval, instance, caps, S3 locations and the budget.

After the ledger write, these outcomes are possible:

| What happens | The entry | What the tool reports |
|---|---|---|
| The second count or the deadline refuses, the code archive exists, or S3 or SageMaker refuses a call | Cancelled | The refusal. The (SHA, spec) pair cannot run again, so push a commit before a new start |
| `CreateTrainingJob` answers `ResourceInUse` | Kept | That SageMaker already has the job. A retried request whose first attempt created the job gets this answer. Call `status` for the job |
| A timeout or another error with no answer from AWS | Kept | That the start failed. The job may exist. Call `status` for the job |

The tool's AWS clients use a connect timeout of 10 seconds, a read timeout of 60 seconds and the standard retry mode with 3 attempts. So a `CreateTrainingJob` call, its retries included, ends a few minutes after the tool sends it.

The job name is `<tag>-<sha7>-<spec>`, where `<tag>` is the deployment's `ManagedBy` tag value (`{name}-{environment}`). The name is fixed by the commit and the spec. So each (SHA, spec) pair runs once, and a second start fails because the ledger entry or the job exists. A new test needs a new spec name or a new commit.

`status` and `stop` accept only names that start with `<tag>-`, so the agent can't read or stop another deployment's jobs.

### The race boundary

The final read in step 8 gets the agent's login, then the review list, then each reviewer's role, then the PR. It catches every change that GitHub shows in those answers: a push or close made before the PR read, and a review or role change made before the review or role read. It does not catch these:

- a review, a dismissal or a role change that GitHub records after the tool read the reviews or that role, for example a request for changes posted while the tool reads the PR,
- a push made after the PR read.

In both cases the job runs the SHA that the tool read, under the approval that it read. A request for changes then stops the next start, not this one. Stop the job with `stop` when it must not run.

## The approval rule

GitHub lists a PR's reviews oldest first. A reviewer's latest decision is their latest review with the state `APPROVED`, `CHANGES_REQUESTED` or `DISMISSED`. A comment-only review does not change a decision. Only a reviewer with the role `admin` or `maintain`, from `GET /repos/{owner}/{repo}/collaborators/{login}/permission`, counts. The `write` role is not enough. The agent's own GitHub account never counts.

- **Explore.** The most recent maintainer whose latest decision is `APPROVED` authorizes the job, at any commit. That review's commit is the approval, and its author is the approver. A push does not end the approval. A newer approving review by a maintainer replaces it, with the budget at its commit.
- **Validate.** A maintainer's latest decision must be `APPROVED`, with a `commit_id` equal to the head SHA. The approval is the head SHA. A push moves the head SHA, so the old approval no longer counts. A head approval that the maintainer's later dismissal or later review replaced does not count either.
- **Both.** No maintainer may have `CHANGES_REQUESTED` as their latest decision. Such a review stops every start, for both phases, until that maintainer approves again or the review is dismissed. Only a latest decision counts, so a dismissed approval does not count.

GitHub's branch protection setting "Dismiss stale pull request approvals when new commits are pushed" dismisses the study approval at every push. Exploration then stops after each push, because each test pushes its plan before its jobs start. Leave this setting off for a program repository. Validation does not need it: a validation job needs an approval at the exact head commit in any case.

## The budget

`<study>/STUDY.md` at the approval holds exactly one fenced block with the info string `budget`. Its body is strict JSON with exactly one key:

````markdown
```budget
{"instance_hours": 20}
```
````

`instance_hours` is a number above 0 and at most `STRANDLY_JOB_MAX_STUDY_HOURS`. The tool reads the file through GitHub's contents API at the approved commit, and the file must be at most 256 KB. A budget at a later, unapproved commit has no effect. To raise the budget, change `STUDY.md` and ask a maintainer to approve that commit.

A job's **reservation** is `instance_count` × `max_runtime_minutes` / 60 instance-hours. The tool asks SageMaker about every ledger entry of the study, a cancelled one included, and counts it in instance-hours:

| SageMaker says | Counts as |
|---|---|
| `InProgress` or `Stopping` | Reserved: the reservation |
| `Completed`, `Failed` or `Stopped` | Used: `BillableTimeInSeconds` × `InstanceCount` / 3600. Without a billable time, `TrainingTimeInSeconds` × `InstanceCount` / 3600. Without either, 0 |
| It does not know the job, and the entry is cancelled | 0 |
| It does not know the job, and the entry is less than 20 minutes old | Reserved: the reservation. The start can still create the job |
| It does not know the job, and the entry is 20 minutes old or older | 0. The start can no longer create the job |

So a job that exists always counts by its status, whatever its entry says. A job starts only when used + reserved + its reservation is at most the budget. The refusal gives the numbers.

These rules give a bound. A start creates its job no later than 10 minutes after its ledger write, plus the time of the `CreateTrainingJob` call and its retries, which ends well inside 20 minutes. So an entry stops reserving hours only when its job runs, has ended, or can no longer start. Parallel starts cannot exceed the budget: each start counts after its own write, so it sees every entry written before it. A job's billed time stays within its own reservation, because SageMaker stops the job at `max_runtime_minutes`, apart from the seconds SageMaker takes to stop it.

## The job ledger

The ledger is the record of every job. Each job has one JSON object at `s3://<bucket>/ledger/<owner>/<repo>/<number>/<job-name>.json`, where `<owner>/<repo>` is the PR's base repository. The tool writes it with `IfNoneMatch="*"`, so S3 refuses a second entry for the same job. Each entry holds these fields:

| Field | Value |
|---|---|
| `job`, `repo`, `pr`, `sha`, `study`, `spec`, `phase` | The job name, the base repository, the PR number, the head SHA, the study directory, the spec name and the phase |
| `approver`, `approval` | The maintainer and the commit of the approval |
| `args`, `instance_type`, `instance_count`, `max_runtime_minutes` | From the job block |
| `created` | The time of the write, in ISO 8601 UTC, for example `2026-12-17T12:00:00Z` |
| `cancelled` | Only on a cancelled entry: the reason. The tool cancels an entry by overwriting it with the same fields and this one |

The tool reads every page of `ListObjectsV2`, so `list` always reads every entry. A start is refused when the PR already has 1,000 entries. A start that finds more than 1,000 entries after its own write cancels its entry and refuses. A bucket policy denies `s3:PutObject` under `ledger/` to every role but the agent runtime role. Another statement denies `s3:DeleteObject` and `s3:DeleteObjectVersion` under `code/`, `jobs/` and `ledger/` to every principal. The bucket is versioned, so S3 keeps every earlier version of an entry.

`list` returns every entry of the PR, oldest first, with these fields: `job`, `phase`, `sha`, `spec`, `args`, `instance`, `max_runtime_minutes`, `created`, `status`, `hours` and `output`. `status` is SageMaker's status, `Cancelled` or `NotFound`. `hours` is the count from the table above. `output` is the location of the job's results, when SageMaker reports one. With `study`, `list` also returns `budget` with `instance_hours`, `approval`, `approver`, `used`, `reserved` and `left`, from the latest maintainer approval. When no approval holds, a maintainer requested changes, or the budget block is not valid, `budget` is `null` and `budget_reason` says why.

## What the tool refuses

The tool refuses the request, and starts nothing, when:

- the PR URL is not a `https://github.com/<owner>/<repo>/pull/<number>` URL, or the repository is not managed,
- the phase is not `explore` or `validate`, or no spec name is given,
- the PR is closed or merged, or no approval meets the rule above,
- `STUDY.md` at the approval is missing, larger than 256 KB, or does not hold exactly one valid `budget` block,
- the job does not fit in the budget,
- the study path is absolute, contains `..`, or is longer than 256 characters. The path becomes a tag value, and SageMaker allows at most 256 characters,
- the plan file is missing at the head SHA, or has no `job <spec>` block, or more than one,
- the block is not strict JSON, has an unknown field, or lacks a required one,
- the entrypoint or analysis is not a `.py` path inside the study, or does not exist at the SHA,
- the instance type is not on the allow-list, or the instance count or runtime is above its cap,
- the study holds a symbolic link, a special file, or a file or directory named `strandly_job.py` at its top level,
- the archive holds an absolute or `..` path, more than 20,000 entries, or more than 1 GB unpacked (headers included),
- the study is larger than 20 MB,
- the PR, its head SHA, the approver or the approval changed between the first check and the first write,
- the ledger already has an entry for the job, or the PR has 1,000 entries.

After the ledger write, the tool cancels the entry and refuses when another start took the rest of the budget, the PR has more than 1,000 entries, the code archive exists, or 10 minutes passed. See the table in [What the tool does](#what-the-tool-does).

## The job block

A plan file holds one fenced block per job spec. The info string is `job <spec>`, and the spec name is 1 to 16 characters of `a-z`, `0-9` and `-`. Each spec name appears once in its file. The body is strict JSON:

````markdown
```job t1
{"entrypoint": "run.py", "analysis": "summarize.py", "args": {"seed": 1},
 "instance_type": "ml.m5.xlarge", "instance_count": 1, "max_runtime_minutes": 60}
```
````

| Field | Rule |
|---|---|
| `entrypoint` | A `.py` path relative to the study directory. It must exist at the SHA |
| `analysis` | A `.py` path relative to the study directory. It must exist at the SHA |
| `args` | Optional. A flat object of strings, numbers and booleans, passed to the entrypoint as `--key value` |
| `instance_type` | On the `STRANDLY_JOB_INSTANCE_TYPES` allow-list |
| `instance_count` | A whole number from 1 to `STRANDLY_JOB_MAX_INSTANCES` |
| `max_runtime_minutes` | A whole number from 1 to 60 times `STRANDLY_JOB_MAX_RUNTIME_HOURS` |

Push a test's plan and its job blocks, then start its jobs. The job runs the head commit, so the commit in the ledger holds the plan that came before the job.

The training container runs `strandly_job.py`. The launcher runs the entrypoint with its arguments. It runs the analysis only if the entrypoint exits with 0. If either script fails, the launcher exits non-zero and the job fails. If the study has a `requirements.txt`, the training container installs it before the launcher starts.

## The evidence layout

| What | Where | Written by |
|---|---|---|
| Study code | `s3://<bucket>/code/<job-name>/sourcedir.tar.gz` | The agent runtime's tool code |
| Results | `s3://<bucket>/jobs/<job-name>/output/model.tar.gz` | SageMaker, with the job role |
| The job ledger | `s3://<bucket>/ledger/<owner>/<repo>/<number>/<job-name>.json` | The agent runtime's tool code |

Numbers in a report come from three sources. Planned inputs, such as seeds, scales, sample sizes, caps, budgets and job `args`, come from the committed job block, `STUDY.md` or `VALIDATION.md`. Empirical results come from a recorded job's output file that the agent downloaded and printed, cited as (`<job>` `<file>`). Accounting values, such as job status, hours and the budget used and left, come from `run_job list`. Numbers from the sandbox are never cited.

The results archive holds everything the job wrote to `$SM_MODEL_DIR`: run files under `runs/`, and the analysis output. An exploration analysis writes `summary.json`, in any JSON form. A validation analysis writes `verdicts.json`:

```json
{"hypotheses": {"H1": {"verdict": "supported", "estimate": 0.042, "interval": [0.011, 0.073],
  "rule": "supported if the 95% CI lower bound > 0"}}}
```

`verdict` is one of `supported`, `not supported` and `inconclusive`.

Each job carries the tags `ManagedBy`, `repo`, `pr`, `sha`, `study`, `spec`, `phase`, `approver` and `approval`. So the job itself records which commit, which phase and which approval it ran under.

## Configuration

Set these in the config secret or the runtime's environment. The tool turns on only with the first three and a deployment profile, which supplies the `ManagedBy` tag value. If any value is invalid, the tool stays off.

| Key | Required | Value |
|---|---|---|
| `STRANDLY_JOB_ROLE_ARN` | Yes | The IAM role SageMaker runs the job as |
| `STRANDLY_JOB_BUCKET` | Yes | The evidence bucket |
| `STRANDLY_JOB_IMAGE` | Yes | The training image URI, for example an AWS Deep Learning Container with the SageMaker training toolkit |
| `STRANDLY_JOB_INSTANCE_TYPES` | No | Comma-separated allow-list. Default `ml.m5.large,ml.m5.xlarge` |
| `STRANDLY_JOB_MAX_RUNTIME_HOURS` | No | The runtime cap per job, 1 to 672. Default 24 |
| `STRANDLY_JOB_MAX_INSTANCES` | No | The instance cap per job. Default 1 |
| `STRANDLY_JOB_MAX_STUDY_HOURS` | No | The cap on a study's budget, in whole instance-hours. Default 100 |

The `ResearchJobs` stack below creates the role and the bucket, and grants the agent runtime what the tool needs.

## Deploy the stack

Set the [stack switches](deploy.md#stack-switches) `research_jobs` to `true` and `research_jobs_image` to the training image URI. The `ResearchJobs` stack attaches grants to the agent runtime and sandbox roles by name, so deploy it after both exist. Its `ConfigKeys` output lists the three keys to add to the config secret.

The stack creates these resources:

| Resource | What it allows |
|---|---|
| Evidence bucket `<name>-<env>-research-<account>` | Private: all four Block Public Access settings, TLS only, S3-managed encryption, versioning, bucket-owner object ownership, kept on stack deletion. A bucket policy refuses writes under `jobs/` from any role but the job role, and writes under `ledger/` from any role but the agent runtime role. It refuses every deletion of an object or an object version under `code/`, `jobs/` and `ledger/`, from every principal. To delete evidence, an account administrator must first remove that statement |
| Job role `<name>-<env>-research-job` | Trusted by `sagemaker.amazonaws.com` only for this account's `training-job/<tag>-*` jobs (`aws:SourceAccount` and `aws:SourceArn`). It reads `code/*`, writes `jobs/*`, writes this deployment's streams in `/aws/sagemaker/TrainingJobs`, and pulls the configured image. It has no access to `ledger/*` |
| Agent runtime grant | `CreateTrainingJob` and `AddTags` on `training-job/<tag>-*`, only with `ManagedBy=<tag>` and the job's tag keys, and `AddTags` only while creating. `DescribeTrainingJob` and `StopTrainingJob` on `training-job/<tag>-*`. `iam:PassRole` on the job role, only to SageMaker. Writes to `code/*`. Reads and writes `ledger/*`, and lists the bucket only under `ledger/` |
| Sandbox grant | Reads `code/*` and `jobs/*`, and lists the bucket. No writes, and it cannot read ledger entries. The record reaches the model only through `run_job list` |
| Check runner grant | `DescribeTrainingJob` on `training-job/<tag>-*`, and the job-name prefix in its environment |

## Wait for the job

A training job can run for hours, and an agent run lives at most 8 hours. So the agent never waits inside a run. After `start`, it arms a check job with the `schedule` tool and ends its turn ([Wait for something](using-strands-factory.md#wait-for-something)). With research jobs on, a check can call `job_status`, which describes one of the deployment's training jobs. This check wakes the conversation once, when the job ends:

```python
job = await job_status("JOB_NAME")
ended = job["status"] in ("Completed", "Failed", "Stopped")
reason = f": {job['failure_reason']}" if job["failure_reason"] else ""
{"fire": ended, "done": ended, "summary": f"{job['name']} ended {job['status']}{reason}"}
```

Replace `JOB_NAME` with the name `start` returned, and arm it every 15 minutes or so. On the wake-up, the agent reads `s3://<bucket>/jobs/<job-name>/output/model.tar.gz` from the sandbox, which has read access.
