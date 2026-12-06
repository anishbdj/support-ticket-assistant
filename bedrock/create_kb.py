"""Day 3 Step 4 — Create the Bedrock Knowledge Base (Sydney, S3 Vectors).
INSURANCE version (Canada, non-life / title insurance).

What this script does, in order:
  1. Creates (or reuses) an S3 Vectors bucket + index (1024 dimensions,
     cosine, float32) to hold the embeddings.
  2. Gets or creates the IAM service role the Knowledge Base needs.
     If KB_ROLE_ARN is set in the environment, that role is used as-is.
  3. Creates (or reuses) the Knowledge Base on S3 Vectors, using
     Titan Text Embeddings V2 (amazon.titan-embed-text-v2:0, 1024 dims).
  4. Creates (or reuses) the S3 data source pointing at the bucket that
     already holds sops.csv (Step 3).
  5. Starts the ingestion job, waits until it finishes, and prints the
     result. Then writes bedrock/kb.json with the KB ID + data source ID.

Run once, from the repo root:
    python bedrock/create_kb.py

It takes several minutes (KB creation + ingestion). Do not stop it.
Re-running it is safe: it reuses anything it already created.

What it does NOT do:
- No OpenSearch Serverless, no Bedrock Agents.
- No live calls happen until you run it — this file only prepares them.

IAM role note (important):
- The script runs as bedrock-dev, which has AmazonBedrockFullAccess +
  AmazonS3FullAccess, but NOT iam:CreateRole / iam:PutRolePolicy /
  iam:PassRole. Creating the role may therefore be DENIED for bedrock-dev.
  If that happens the script stops with a plain message telling you how
  to create the role as the account owner (CloudShell) and re-run with
  KB_ROLE_ARN set. See KB_STEPS.md.
"""

import json
import os
import sys
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv
import boto3
from botocore.exceptions import ClientError

REGION = "ap-southeast-2"
ACCOUNT_ID = "071026217471"

DATA_BUCKET = "support-ticket-sops-071026217471"   # holds sops.csv (Step 3)
VECTOR_BUCKET = "support-ticket-vectors-071026217471"
INDEX_NAME = "insurance-sops-titan-1024"
KB_NAME = "insurance-sops-kb"
DATA_SOURCE_NAME = "insurance-sops-s3"
ROLE_NAME = "BedrockInsuranceKbRole"

EMBEDDING_MODEL_ARN = (
    "arn:aws:bedrock:ap-southeast-2::foundation-model/amazon.titan-embed-text-v2:0"
)
INDEX_ARN = (
    f"arn:aws:s3vectors:{REGION}:{ACCOUNT_ID}:bucket/{VECTOR_BUCKET}/index/{INDEX_NAME}"
)

HERE = Path(__file__).parent
KB_JSON = HERE / "kb.json"

TRUST_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Principal": {"Service": "bedrock.amazonaws.com"},
            "Action": "sts:AssumeRole",
            "Condition": {
                "StringEquals": {"aws:SourceAccount": ACCOUNT_ID},
                "ArnLike": {
                    "aws:SourceArn": (
                        f"arn:aws:bedrock:{REGION}:{ACCOUNT_ID}:knowledge-base/*"
                    )
                },
            },
        }
    ],
}

PERMISSIONS_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Sid": "EmbedWithTitanV2",
            "Effect": "Allow",
            "Action": "bedrock:InvokeModel",
            "Resource": EMBEDDING_MODEL_ARN,
        },
        {
            "Sid": "ReadSopsBucket",
            "Effect": "Allow",
            "Action": ["s3:ListBucket", "s3:GetObject"],
            "Resource": [
                f"arn:aws:s3:::{DATA_BUCKET}",
                f"arn:aws:s3:::{DATA_BUCKET}/*",
            ],
        },
        {
            "Sid": "WriteVectors",
            "Effect": "Allow",
            "Action": [
                "s3vectors:PutVectors",
                "s3vectors:GetVectors",
                "s3vectors:DeleteVectors",
                "s3vectors:QueryVectors",
                "s3vectors:GetIndex",
            ],
            "Resource": INDEX_ARN,
        },
    ],
}


def fail(message):
    """Stop with a plain error message (no traceback dump)."""
    print(f"\nERROR: {message}")
    sys.exit(1)


def ensure_vector_store(s3v):
    """Create (or reuse) the S3 Vectors bucket + index. Returns the index ARN."""
    print(f"[1/5] S3 Vectors bucket: {VECTOR_BUCKET}")
    try:
        s3v.get_vector_bucket(vectorBucketName=VECTOR_BUCKET)
        print("  Bucket already exists — reusing it.")
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NotFoundException", "ValidationException"):
            s3v.create_vector_bucket(vectorBucketName=VECTOR_BUCKET)
            print("  Bucket created.")
        else:
            fail(f"Could not check/create the vector bucket: {e}")

    print(f"  Index: {INDEX_NAME} (1024 dimensions, cosine, float32)")
    try:
        resp = s3v.get_index(vectorBucketName=VECTOR_BUCKET, indexName=INDEX_NAME)
        index_arn = resp["index"]["indexArn"]
        print("  Index already exists — reusing it.")
        return index_arn
    except ClientError as e:
        if e.response["Error"]["Code"] not in ("NotFoundException", "ValidationException"):
            fail(f"Could not check the vector index: {e}")
    # Bedrock needs these two keys non-filterable, or long chunks can
    # blow through the per-vector metadata limit.
    s3v.create_index(
        vectorBucketName=VECTOR_BUCKET,
        indexName=INDEX_NAME,
        dataType="float32",
        dimension=1024,
        distanceMetric="cosine",
        metadataConfiguration={
            "nonFilterableMetadataKeys": ["AMAZON_BEDROCK_TEXT", "AMAZON_BEDROCK_METADATA"]
        },
    )
    print("  Index created.")
    return INDEX_ARN


def ensure_service_role(iam):
    """Get or create the KB service role. Returns its ARN.

    Returns None (and stops) if bedrock-dev is not allowed to create it.
    """
    env_arn = os.getenv("KB_ROLE_ARN")
    if env_arn:
        print(f"[2/5] Using KB_ROLE_ARN from the environment:\n  {env_arn}")
        return env_arn

    print(f"[2/5] IAM service role: {ROLE_NAME}")
    try:
        role = iam.get_role(RoleName=ROLE_NAME)["Role"]
        print("  Role already exists — reusing it.")
        return role["Arn"]
    except ClientError as e:
        if e.response["Error"]["Code"] != "NoSuchEntity":
            fail(f"Could not check the IAM role: {e}")

    print("  Role does not exist — trying to create it as bedrock-dev...")
    try:
        role = iam.create_role(
            RoleName=ROLE_NAME,
            AssumeRolePolicyDocument=json.dumps(TRUST_POLICY),
            Description="Service role for the insurance SOPs Bedrock Knowledge Base",
        )["Role"]
        iam.put_role_policy(
            RoleName=ROLE_NAME,
            PolicyName="insurance-kb-access",
            PolicyDocument=json.dumps(PERMISSIONS_POLICY),
        )
        print("  Role created. Waiting 15s for IAM to propagate...")
        time.sleep(15)
        return role["Arn"]
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code in ("AccessDenied", "AccessDeniedException"):
            fail(
                "bedrock-dev is NOT allowed to create IAM roles in this account "
                f"({code}). This is expected: bedrock-dev has Bedrock + S3 access "
                "only, not IAM access, and the account's organisation policies "
                "also block some IAM actions for IAM users.\n"
                "Fallback — do this once, as the account owner, in CloudShell "
                "(console, Sydney region):\n"
                "  1. Create the role with the trust policy in KB_STEPS.md "
                "(bedrock.amazonaws.com, SourceAccount 071026217471).\n"
                "  2. Attach the permissions policy in KB_STEPS.md (Titan "
                "InvokeModel, S3 read on the sops bucket, S3 Vectors on the index).\n"
                "  3. Re-run this script with the role ARN:\n"
                f"       KB_ROLE_ARN=arn:aws:iam::{ACCOUNT_ID}:role/{ROLE_NAME} "
                "python bedrock/create_kb.py"
            )
        fail(f"Could not create the IAM role: {e}")


def ensure_knowledge_base(agent, role_arn, index_arn):
    """Create (or reuse) the Knowledge Base. Returns the KB ID."""
    print(f"[3/5] Knowledge Base: {KB_NAME}")
    # Reuse an existing KB with this name (e.g. a previous run created it
    # but stopped before writing kb.json). AWS KB status is ACTIVE, not
    # AVAILABLE — the old code waited for AVAILABLE and wrongly failed.
    try:
        for summary in agent.list_knowledge_bases()["knowledgeBaseSummaries"]:
            if summary["name"] == KB_NAME:
                kb_id = summary["knowledgeBaseId"]
                status = agent.get_knowledge_base(knowledgeBaseId=kb_id)["knowledgeBase"]["status"]
                print(f"  KB already exists — reusing it: {kb_id} (status {status})")
                return kb_id
    except ClientError as e:
        fail(f"Could not list knowledge bases: {e}")
    if KB_JSON.exists():
        saved = json.loads(KB_JSON.read_text())
        kb_id = saved.get("knowledgeBaseId")
        if kb_id:
            try:
                kb = agent.get_knowledge_base(knowledgeBaseId=kb_id)["knowledgeBase"]
                print(f"  KB already exists — reusing it: {kb_id} (status {kb['status']})")
                return kb_id
            except ClientError:
                print("  Saved KB ID no longer exists — creating a new one.")
    try:
        kb = agent.create_knowledge_base(
            name=KB_NAME,
            description="Insurance SOPs (100 SOPs, 200 scenarios) for the Support Ticket Intelligence Assistant",
            roleArn=role_arn,
            knowledgeBaseConfiguration={
                "type": "VECTOR",
                "vectorKnowledgeBaseConfiguration": {
                    "embeddingModelArn": EMBEDDING_MODEL_ARN,
                    "embeddingModelConfiguration": {
                        "bedrockEmbeddingModelConfiguration": {
                            "dimensions": 1024,
                            "embeddingDataType": "FLOAT32",
                        }
                    },
                },
            },
            storageConfiguration={
                "type": "S3_VECTORS",
                # indexArn alone is valid; do NOT also pass vectorBucketArn/indexName.
                "s3VectorsConfiguration": {"indexArn": index_arn},
            },
        )["knowledgeBase"]
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code in ("AccessDenied", "AccessDeniedException"):
            fail(
                "CreateKnowledgeBase was denied. Most likely bedrock-dev lacks "
                "iam:PassRole on the KB service role (PassRole is not part of "
                "AmazonBedrockFullAccess). Ask the account owner to add "
                "iam:PassRole for this role to bedrock-dev, or run this script "
                "as the owner, then re-run it.\n"
                f"Original error: {e}"
            )
        fail(f"Could not create the Knowledge Base: {e}")
    kb_id = kb["knowledgeBaseId"]
    print(f"  KB created: {kb_id} — waiting for it to become available...")
    status = None
    for _ in range(40):  # up to ~10 minutes
        status = agent.get_knowledge_base(knowledgeBaseId=kb_id)["knowledgeBase"]["status"]
        if status != "CREATING":
            break
        time.sleep(15)
    # AWS reports a ready Knowledge Base as ACTIVE, not AVAILABLE.
    if status != "ACTIVE":
        fail(f"Knowledge Base did not become ACTIVE (status is {status}).")
    print(f"  KB is ACTIVE: {kb_id}")
    return kb_id


def ensure_data_source(agent, kb_id):
    """Create (or reuse) the S3 data source. Returns the data source ID."""
    print(f"[4/5] Data source: {DATA_SOURCE_NAME} (S3 bucket {DATA_BUCKET}, sops.csv)")
    try:
        for ds in agent.list_data_sources(knowledgeBaseId=kb_id)["dataSourceSummaries"]:
            if ds["name"] == DATA_SOURCE_NAME:
                print(f"  Data source already exists — reusing it: {ds['dataSourceId']}")
                return ds["dataSourceId"]
    except ClientError as e:
        fail(f"Could not list data sources: {e}")
    try:
        ds = agent.create_data_source(
            knowledgeBaseId=kb_id,
            name=DATA_SOURCE_NAME,
            description="Insurance SOPs CSV (sops.csv) in S3",
            dataDeletionPolicy="DELETE",  # vectors are removed if the data source is deleted
            dataSourceConfiguration={
                "type": "S3",
                "s3Configuration": {
                    "bucketArn": f"arn:aws:s3:::{DATA_BUCKET}",
                    "bucketOwnerAccountId": ACCOUNT_ID,
                    "inclusionPrefixes": ["sops.csv"],
                },
            },
            vectorIngestionConfiguration={
                "chunkingConfiguration": {
                    "chunkingStrategy": "FIXED_SIZE",
                    "fixedSizeChunkingConfiguration": {
                        "maxTokens": 300,
                        "overlapPercentage": 20,
                    },
                }
            },
        )["dataSource"]
    except ClientError as e:
        fail(f"Could not create the data source: {e}")
    print(f"  Data source created: {ds['dataSourceId']}")
    return ds["dataSourceId"]


def run_ingestion(agent, kb_id, ds_id):
    """Start the ingestion job and wait for it to finish."""
    print("[5/5] Ingestion job — syncing sops.csv into the vector index...")
    job = agent.start_ingestion_job(
        knowledgeBaseId=kb_id,
        dataSourceId=ds_id,
        clientToken=str(uuid.uuid4()),
    )["ingestionJob"]
    job_id = job["ingestionJobId"]
    print(f"  Job started: {job_id}")
    for _ in range(120):  # up to ~30 minutes
        job = agent.get_ingestion_job(
            knowledgeBaseId=kb_id, dataSourceId=ds_id, ingestionJobId=job_id
        )["ingestionJob"]
        status = job["status"]
        if status in ("COMPLETE", "FAILED", "STOPPED"):
            break
        time.sleep(15)
    print(f"  Job finished with status: {status}")
    print(f"  Statistics: {job.get('statistics', {})}")
    for reason in job.get("failureReasons", []):
        print(f"  FAIL: {reason}")
    if status != "COMPLETE":
        fail(f"Ingestion did not complete (status {status}). Read the failure reasons above.")
    failed = job.get("statistics", {}).get("numberOfDocumentsFailed", 0)
    if failed:
        fail(f"Ingestion completed but {failed} document(s) failed. Read the failure reasons above.")
    print("  Ingestion COMPLETE — 0 documents failed.")


def main() -> None:
    load_dotenv()
    if not os.getenv("AWS_ACCESS_KEY_ID") or not os.getenv("AWS_SECRET_ACCESS_KEY"):
        fail(
            "AWS credentials are missing from .env. Add AWS_ACCESS_KEY_ID, "
            "AWS_SECRET_ACCESS_KEY and AWS_REGION=ap-southeast-2, then re-run."
        )
    s3v = boto3.client("s3vectors", region_name=REGION)
    iam = boto3.client("iam", region_name=REGION)
    agent = boto3.client("bedrock-agent", region_name=REGION)

    index_arn = ensure_vector_store(s3v)
    role_arn = ensure_service_role(iam)
    kb_id = ensure_knowledge_base(agent, role_arn, index_arn)
    ds_id = ensure_data_source(agent, kb_id)
    run_ingestion(agent, kb_id, ds_id)

    KB_JSON.write_text(json.dumps({
        "knowledgeBaseId": kb_id,
        "dataSourceId": ds_id,
        "vectorBucket": VECTOR_BUCKET,
        "indexName": INDEX_NAME,
        "indexArn": index_arn,
        "roleArn": role_arn,
        "region": REGION,
    }, indent=2))
    print("\nDone — Knowledge Base is ready.")
    print(f"  KB ID: {kb_id}")
    print(f"  Data source ID: {ds_id}")
    print(f"  IDs saved to: {KB_JSON}")
    print("Next: python bedrock/test_kb.py")


if __name__ == "__main__":
    main()
