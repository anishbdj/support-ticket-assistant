"""Day 3 cleanup — Delete the Knowledge Base and all its Day 3 resources.

Run ONCE, from the repo root, AFTER the Day 3 demo is recorded:
    python bedrock/delete_kb.py

Deletes, in order:
  1. The data source (vectors are removed with it — dataDeletionPolicy DELETE)
  2. The Knowledge Base
  3. The S3 Vectors index, then the vector bucket
  4. The sops.csv object in the S3 data bucket, then the bucket itself

The IAM service role is NOT deleted here, so it can be reused if Day 3
is run again. Delete it by hand in the console if you never need it again.

Reads the IDs from bedrock/kb.json (written by create_kb.py), or from
KB_ID / DATA_SOURCE_ID environment variables. Prints each step.
"""

import json
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
import boto3
from botocore.exceptions import ClientError

REGION = "ap-southeast-2"
DATA_BUCKET = "support-ticket-sops-071026217471"

HERE = Path(__file__).parent
KB_JSON = HERE / "kb.json"


def main() -> None:
    load_dotenv()
    kb_id = os.getenv("KB_ID")
    ds_id = os.getenv("DATA_SOURCE_ID")
    vector_bucket = None
    index_name = None
    if KB_JSON.exists():
        saved = json.loads(KB_JSON.read_text())
        kb_id = kb_id or saved.get("knowledgeBaseId")
        ds_id = ds_id or saved.get("dataSourceId")
        vector_bucket = saved.get("vectorBucket")
        index_name = saved.get("indexName")
    if not kb_id:
        print("ERROR: No KB ID found in bedrock/kb.json or KB_ID. Nothing to delete.")
        sys.exit(1)

    agent = boto3.client("bedrock-agent", region_name=REGION)
    s3v = boto3.client("s3vectors", region_name=REGION)
    s3 = boto3.client("s3", region_name=REGION)

    if ds_id:
        print(f"Deleting data source {ds_id}...")
        try:
            agent.delete_data_source(knowledgeBaseId=kb_id, dataSourceId=ds_id)
            print("  Data source deleted.")
        except ClientError as e:
            print(f"  Could not delete data source (may already be gone): {e}")

    print(f"Deleting Knowledge Base {kb_id}...")
    try:
        agent.delete_knowledge_base(knowledgeBaseId=kb_id)
        print("  Knowledge Base deleted.")
    except ClientError as e:
        print(f"  Could not delete Knowledge Base (may already be gone): {e}")
    time.sleep(10)

    if vector_bucket and index_name:
        print(f"Deleting vector index {index_name}...")
        try:
            s3v.delete_index(vectorBucketName=vector_bucket, indexName=index_name)
            print("  Index deleted.")
        except ClientError as e:
            print(f"  Could not delete index (may already be gone): {e}")
        print(f"Deleting vector bucket {vector_bucket}...")
        try:
            s3v.delete_vector_bucket(vectorBucketName=vector_bucket)
            print("  Vector bucket deleted.")
        except ClientError as e:
            print(f"  Could not delete vector bucket (may already be gone): {e}")

    print(f"Deleting sops.csv from S3 bucket {DATA_BUCKET}, then the bucket...")
    try:
        s3.delete_object(Bucket=DATA_BUCKET, Key="sops.csv")
        s3.delete_bucket(Bucket=DATA_BUCKET)
        print("  S3 data bucket deleted.")
    except ClientError as e:
        print(f"  Could not delete the S3 bucket (check it is empty): {e}")

    if KB_JSON.exists():
        KB_JSON.unlink()
        print("  Removed bedrock/kb.json.")
    print("\nDone — Day 3 resources deleted. Check Cost Explorer tomorrow.")


if __name__ == "__main__":
    main()
