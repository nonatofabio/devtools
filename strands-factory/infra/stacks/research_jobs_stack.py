"""ResearchJobsStack: the evidence bucket, the SageMaker job role, and the grants around them.

On with ``-c research_jobs=true`` and ``-c research_jobs_image=<ECR image URI>``. The agent runtime
may create, read and stop only this deployment's training jobs (``<tag>-*``), only while tagging them,
and may pass only the job role, only to SageMaker. It writes study code under ``code/``. It alone
writes the job ledger under ``ledger/``. Only the job role writes results under ``jobs/``. The
sandbox reads code and results, writes neither, and cannot read ledger entries. No principal may
delete an object or an object version under ``code/``, ``jobs/`` or ``ledger/``. The grants attach to
the agent and sandbox roles by their fixed names, so deploy this stack after both exist.
See docs/research-jobs.md.
"""

from __future__ import annotations

import re

from aws_cdk import CfnOutput, RemovalPolicy, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_s3 as s3
from constructs import Construct

from .common import JOB_TAG_KEYS, MANAGED_BY_TAG_KEY, Naming

_ECR_IMAGE = re.compile(
    r"([0-9]{12})\.dkr\.ecr\.([a-z0-9-]+)\.amazonaws\.com/([a-z0-9][a-z0-9._/-]*)(?::[\w.-]+|@sha256:[0-9a-f]{64})"
)
#: SageMaker writes every training job's logs to this group, one stream per job instance.
TRAINING_LOG_GROUP = "/aws/sagemaker/TrainingJobs"


class ResearchJobsStack(Stack):
    def __init__(
        self, scope: Construct, construct_id: str, *, naming: Naming, image: str, **kwargs: object
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        match = _ECR_IMAGE.fullmatch(image)
        if not match:
            raise ValueError(
                "research_jobs_image must be an ECR image URI, such as an AWS Deep Learning Container: "
                "<account>.dkr.ecr.<region>.amazonaws.com/<repository>:<tag>"
            )
        registry, image_region, repository = match.groups()
        jobs = f"arn:aws:sagemaker:{self.region}:{self.account}:training-job/{naming.job_prefix}*"

        bucket = s3.Bucket(
            self,
            "EvidenceBucket",
            bucket_name=naming.research_bucket(self.account),
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            versioned=True,
            object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
            removal_policy=RemovalPolicy.RETAIN,
        )
        code, results = bucket.arn_for_objects("code/*"), bucket.arn_for_objects("jobs/*")
        ledger = bucket.arn_for_objects("ledger/*")
        agent_role = iam.Role.from_role_name(self, "AgentExecRole", naming.agent_runtime_exec_role)

        role = iam.Role(
            self,
            "JobRole",
            role_name=naming.research_job_role,
            # Only this deployment's training jobs may assume it (SageMaker's confused-deputy guidance).
            assumed_by=iam.ServicePrincipal(
                "sagemaker.amazonaws.com",
                conditions={
                    "StringEquals": {"aws:SourceAccount": self.account},
                    "ArnLike": {"aws:SourceArn": jobs},
                },
            ),
            description="Runs research jobs: reads code/, writes jobs/ and its logs, pulls the image.",
        )
        logs = f"arn:aws:logs:{self.region}:{self.account}:log-group:{TRAINING_LOG_GROUP}"
        for statement in (
            iam.PolicyStatement(sid="ReadCode", actions=["s3:GetObject"], resources=[code]),
            iam.PolicyStatement(sid="WriteResults", actions=["s3:PutObject"], resources=[results]),
            iam.PolicyStatement(
                sid="LogGroup",
                actions=["logs:CreateLogGroup", "logs:DescribeLogStreams"],
                resources=[logs, f"{logs}:*"],
            ),
            iam.PolicyStatement(
                sid="LogStreams",
                actions=["logs:CreateLogStream", "logs:PutLogEvents"],
                resources=[f"{logs}:log-stream:{naming.job_prefix}*"],
            ),
            # GetAuthorizationToken has no resource type.
            iam.PolicyStatement(sid="RegistryToken", actions=["ecr:GetAuthorizationToken"], resources=["*"]),
            iam.PolicyStatement(
                sid="PullTrainingImage",
                actions=["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"],
                resources=[f"arn:aws:ecr:{image_region}:{registry}:repository/{repository}"],
            ),
        ):
            role.add_to_policy(statement)
        # Holds even if someone later grants a broader S3 write: results come from the job role only.
        bucket.add_to_resource_policy(
            iam.PolicyStatement(
                sid="ResultsOnlyFromTheJobRole",
                effect=iam.Effect.DENY,
                principals=[iam.AnyPrincipal()],
                actions=["s3:PutObject"],
                resources=[results],
                conditions={"ArnNotEquals": {"aws:PrincipalArn": role.role_arn}},
            )
        )
        # The job ledger is the record of every job: only the agent runtime's tool code writes it.
        bucket.add_to_resource_policy(
            iam.PolicyStatement(
                sid="LedgerOnlyFromTheAgent",
                effect=iam.Effect.DENY,
                principals=[iam.AnyPrincipal()],
                actions=["s3:PutObject"],
                resources=[ledger],
                conditions={"ArnNotEquals": {"aws:PrincipalArn": agent_role.role_arn}},
            )
        )
        # Evidence is never deleted, by any principal: the versioned bucket keeps every version.
        bucket.add_to_resource_policy(
            iam.PolicyStatement(
                sid="EvidenceIsNeverDeleted",
                effect=iam.Effect.DENY,
                principals=[iam.AnyPrincipal()],
                actions=["s3:DeleteObject", "s3:DeleteObjectVersion"],
                resources=[code, results, ledger],
            )
        )

        request_tag = {f"aws:RequestTag/{MANAGED_BY_TAG_KEY}": naming.agent_tag}
        tag_keys = {"aws:TagKeys": list(JOB_TAG_KEYS)}
        iam.Policy(
            self,
            "AgentPolicy",
            policy_name=f"{naming.hyphen}-research-jobs-agent",
            roles=[agent_role],
            statements=[
                iam.PolicyStatement(
                    sid="CreateResearchJobs",
                    actions=["sagemaker:CreateTrainingJob"],
                    resources=[jobs],
                    conditions={"StringEquals": request_tag, "ForAllValues:StringEquals": tag_keys},
                ),
                # Tags only while creating, so AddTags cannot pull another job into the boundary.
                iam.PolicyStatement(
                    sid="TagResearchJobsOnCreate",
                    actions=["sagemaker:AddTags"],
                    resources=[jobs],
                    conditions={
                        "StringEquals": {**request_tag, "sagemaker:TaggingAction": "CreateTrainingJob"},
                        "ForAllValues:StringEquals": tag_keys,
                    },
                ),
                iam.PolicyStatement(
                    sid="OperateResearchJobs",
                    actions=["sagemaker:DescribeTrainingJob", "sagemaker:StopTrainingJob"],
                    resources=[jobs],
                ),
                iam.PolicyStatement(
                    sid="PassResearchJobRole",
                    actions=["iam:PassRole"],
                    resources=[role.role_arn],
                    conditions={"StringEquals": {"iam:PassedToService": "sagemaker.amazonaws.com"}},
                ),
                iam.PolicyStatement(sid="WriteResearchCode", actions=["s3:PutObject"], resources=[code]),
                iam.PolicyStatement(
                    sid="RecordResearchJobs", actions=["s3:GetObject", "s3:PutObject"], resources=[ledger]
                ),
                iam.PolicyStatement(
                    sid="ListResearchJobs",
                    actions=["s3:ListBucket"],
                    resources=[bucket.bucket_arn],
                    conditions={"StringLike": {"s3:prefix": "ledger/*"}},
                ),
            ],
        )
        iam.Policy(
            self,
            "SandboxPolicy",
            policy_name=f"{naming.hyphen}-research-jobs-sandbox",
            roles=[iam.Role.from_role_name(self, "SandboxExecRole", naming.sandbox_exec_role)],
            statements=[
                iam.PolicyStatement(
                    sid="ReadResearchEvidence", actions=["s3:GetObject"], resources=[code, results]
                ),
                iam.PolicyStatement(
                    sid="ListResearchEvidence", actions=["s3:ListBucket"], resources=[bucket.bucket_arn]
                ),
            ],
        )

        CfnOutput(self, "EvidenceBucketName", value=bucket.bucket_name)
        CfnOutput(self, "JobRoleArn", value=role.role_arn)
        CfnOutput(
            self,
            "ConfigKeys",
            description="Add these to the config secret to turn on the run_job tool.",
            value=f"STRANDLY_JOB_BUCKET={bucket.bucket_name} STRANDLY_JOB_ROLE_ARN={role.role_arn} "
            f"STRANDLY_JOB_IMAGE={image}",
        )
