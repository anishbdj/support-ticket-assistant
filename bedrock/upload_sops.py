"""Day 3 Step 3 — Upload the insurance SOPs to S3 (Sydney).
INSURANCE version (Canada, non-life / title insurance).

Uploads the single sops.csv (100 SOPs, 200 scenarios) to an S3 bucket.
That bucket is the data source the Bedrock Knowledge Base will read
from in Step 4.

Run once, from the repo root:
    python bedrock/upload_sops.py
Expect: "Uploaded: sops.csv" and "Done — 1 file in S3."

Notes:
- Region is ap-southeast-2 (Sydney) — our Day 3 region, not us-east-1.
- Sydney buckets need CreateBucketConfiguration with the region set.
- If the bucket already exists (owned by you), the script skips
  creating it and just uploads — do not guess a new bucket name.
"""

import boto3
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

REGION = "ap-southeast-2"
BUCKET = "support-ticket-sops-071026217471"

HERE = Path(__file__).parent
SOPS_CSV = HERE.parent / "sops.csv"


def main() -> None:
    s3 = boto3.client("s3", region_name=REGION)
    try:
        s3.create_bucket(
            Bucket=BUCKET,
            CreateBucketConfiguration={"LocationConstraint": REGION},
        )
        print(f"Bucket created: {BUCKET}")
    except s3.exceptions.BucketAlreadyOwnedByYou:
        print(f"Bucket already exists (yours): {BUCKET}")
    except Exception as e:
        # BucketAlreadyExists (owned by someone else) would land here.
        print(f"Could not create bucket: {e}")
        raise SystemExit("Stop here and report this error — do not guess a new bucket name.")

    s3.upload_file(str(SOPS_CSV), BUCKET, "sops.csv")
    print("Uploaded: sops.csv")
    print("Done — 1 file in S3.")


if __name__ == "__main__":
    main()
