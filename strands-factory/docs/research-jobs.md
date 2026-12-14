---
title: "Research jobs"
description: "Run a study's preregistered job as a SageMaker training job, only after a maintainer approves the study pull request at its head commit."
---

# Research jobs

A research program keeps its studies in a GitHub repository. Each study is a pull request (PR) with a `PREREG.md` file that fixes the question, the decision rules and the jobs to run. The `run_job` tool runs those jobs as Amazon SageMaker training jobs. The agent decides what to ask for, the sandbox explores, and the training job measures.

## What the tool does

`run_job` has three actions.

| Action | Input | What it does |
|---|---|---|
| `start` | `pr_url`, `study`, `spec` (default `primary`) | Checks the approval, reads the job spec, uploads the study code, and creates the training job |
| `status` | `job` | Returns the job's status, secondary status, failure reason, end time and output location |
| `stop` | `job` | Stops the job |

Only the top agent gets the tool. A subagent never gets it, even when its role lists it. The tool exists only when GitHub is on and the job configuration below is present and valid.

The model's input names a PR, a study directory and a spec name. Every value that matters for security comes from GitHub's answers or from configuration. The head commit, the approver, the approver's role and the job spec come from GitHub. The role, the bucket, the image and the caps come from configuration.

`start` works in this order:

1. It parses the PR URL. The repository must be one the deployment manages, the same check `use_github` applies to writes.
2. It reads the PR. The PR must be open. The tool takes the PR's head commit (SHA).
3. It checks the approval at that SHA (see [The approval rule](#the-approval-rule)).
4. It downloads the repository archive at the SHA and keeps only the study directory.
5. It reads the `job <spec>` block from the study's `PREREG.md` and checks every field against the caps.
6. Right before the upload, it reads the reviews and the approver's role again, then the PR last. The same approval must still hold, and the PR must still be open in the same repository at the same SHA. Otherwise nothing is written. This catches a push, close or review change made before that last PR read. A push after the last read can't be caught: the job then runs the SHA that was approved, and a new run needs a new approval.
7. It adds a trusted launcher, `strandly_job.py`, and uploads the archive to the evidence bucket.
8. It creates the training job and returns the job name, SHA, approver, instance, caps and S3 locations.

The job name is `<tag>-<sha7>-<spec>`, where `<tag>` is the deployment's `ManagedBy` tag value (`{name}-{environment}`). The name is fixed by the commit and the spec. So each (SHA, spec) pair runs once, and a second start fails because the job exists. A new commit needs a new approval.

`status` and `stop` accept only names that start with `<tag>-`, so the agent can't read or stop another deployment's jobs.

## The approval rule

A job starts only when all of these hold, as GitHub reports them:

- Some review has the state `APPROVED` and its `commit_id` equals the head SHA.
- The reviewer is not the agent's own GitHub account.
- GitHub's `GET /repos/{owner}/{repo}/collaborators/{login}/permission` gives the reviewer the role `admin` or `maintain`. The `write` role is not enough.
- No admin or maintainer has `CHANGES_REQUESTED` as their latest review. A comment-only review does not change a reviewer's latest decision.

A push to the PR moves the head SHA, so the old approval no longer counts. A dismissed approval does not count either.

## What the tool refuses

The tool refuses the request, and starts nothing, when:

- the PR URL is not a `https://github.com/<owner>/<repo>/pull/<number>` URL, or the repository is not managed,
- the PR is closed or merged, or no approval meets the rule above,
- the study path is absolute, contains `..`, is longer than 256 characters, or has no `PREREG.md` at the SHA. The path becomes a tag value, and SageMaker allows at most 256 characters,
- `PREREG.md` has no `job <spec>` block, or more than one,
- the block is not strict JSON, has an unknown field, or lacks a required one,
- the entrypoint or analysis is not a `.py` path inside the study, or does not exist at the SHA,
- the instance type is not on the allow-list, or the instance count or runtime is above its cap,
- the study holds a symbolic link, a special file, or a file or directory named `strandly_job.py` at its top level,
- the archive holds an absolute or `..` path, more than 20,000 entries, or more than 1 GB unpacked (headers included),
- the study is larger than 20 MB,
- the PR, its head SHA or the approval changed between the first check and the upload.

## The job block

A study's `PREREG.md` holds one fenced block per job spec. The info string is `job <spec>`, and the spec name is 1 to 16 characters of `a-z`, `0-9` and `-`. The body is strict JSON:

````markdown
```job primary
{"entrypoint": "run.py", "analysis": "analyze.py", "args": {"seed": 1},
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

A reproducibility run is a second spec, for example `replication` with other seeds. The same approval freezes both specs.

The training container runs `strandly_job.py`. The launcher runs the entrypoint with its arguments. It runs the analysis only if the entrypoint exits with 0. If either script fails, the launcher exits non-zero and the job fails. If the study has a `requirements.txt`, the training container installs it before the launcher starts.

## The evidence layout

| What | Where | Written by |
|---|---|---|
| Study code | `s3://<bucket>/code/<job-name>/sourcedir.tar.gz` | The agent runtime's tool code |
| Results | `s3://<bucket>/jobs/<job-name>/output/model.tar.gz` | SageMaker, with the job role |

The results archive holds everything the job wrote to `$SM_MODEL_DIR`: run files under `runs/` and `verdicts.json` from the analysis script.

```json
{"hypotheses": {"H1": {"verdict": "supported", "estimate": 0.042, "interval": [0.011, 0.073],
  "rule": "supported if the 95% CI lower bound > 0"}}}
```

`verdict` is one of `supported`, `not supported` and `inconclusive`.

Each job carries the tags `ManagedBy`, `repo`, `pr`, `sha`, `study`, `spec` and `approver`. So the job itself records which commit and which approval it ran under.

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

The `ResearchJobs` stack below creates the role and the bucket, and grants the agent runtime what the tool needs.

## Deploy the stack

Set the [stack switches](deploy.md#stack-switches) `research_jobs` to `true` and `research_jobs_image` to the training image URI. The `ResearchJobs` stack attaches grants to the agent runtime and sandbox roles by name, so deploy it after both exist. Its `ConfigKeys` output lists the three keys to add to the config secret.

The stack creates these resources:

| Resource | What it allows |
|---|---|
| Evidence bucket `<name>-<env>-research-<account>` | Private: all four Block Public Access settings, TLS only, S3-managed encryption, versioning, bucket-owner object ownership, kept on stack deletion. A bucket policy refuses writes under `jobs/` from any role but the job role |
| Job role `<name>-<env>-research-job` | Trusted by `sagemaker.amazonaws.com` only for this account's `training-job/<tag>-*` jobs (`aws:SourceAccount` and `aws:SourceArn`). It reads `code/*`, writes `jobs/*`, writes this deployment's streams in `/aws/sagemaker/TrainingJobs`, and pulls the configured image |
| Agent runtime grant | `CreateTrainingJob` and `AddTags` on `training-job/<tag>-*`, only with `ManagedBy=<tag>` and the job's tag keys, and `AddTags` only while creating. `DescribeTrainingJob` and `StopTrainingJob` on `training-job/<tag>-*`. `iam:PassRole` on the job role, only to SageMaker. Writes to `code/*` |
| Sandbox grant | Reads `code/*` and `jobs/*`, and lists the bucket. No writes |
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
