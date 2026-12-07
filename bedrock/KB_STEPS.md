# Day 3 Step 4 — Bedrock Knowledge Base (Sydney, S3 Vectors)

Insurance version: 100 SOPs / 200 scenarios in `sops.csv`, already uploaded
to S3 bucket `support-ticket-sops-071026217471` (Step 3, done).

- Region: **ap-southeast-2 (Sydney)** — the account's assigned region.
- Vector store: **S3 Vectors** (no OpenSearch Serverless — that costs ~$350/month).
- Embedding model: **Titan Text Embeddings V2** (`amazon.titan-embed-text-v2:0`),
  **1024 dimensions**, float32, cosine.
- Answer model: **Claude Sonnet 4.6**, Australia inference profile
  `au.anthropic.claude-sonnet-4-6` (FTU form already submitted, works).
- No Bedrock Agents anywhere in Day 3.

## Files (in `bedrock/`)

| File | What it does |
|---|---|
| `create_kb.py` | Creates vector bucket + index, IAM role, Knowledge Base, S3 data source, starts ingestion, waits, writes `kb.json` |
| `test_kb.py` | Asks one question via RetrieveAndGenerate, prints the answer + citations |
| `delete_kb.py` | Deletes the KB, data source, vector index/bucket, and the S3 data bucket (run after the demo) |

All three use only `boto3` + stdlib + `dotenv`, region `ap-southeast-2`,
and read AWS keys from `.env` (never committed).

## Step 1 — Copy the files into the Codespace

Copy `bedrock/create_kb.py`, `bedrock/test_kb.py` and `bedrock/delete_kb.py`
into the repo's `bedrock/` folder (next to `test_claude.py`).
No new packages are needed — `boto3` is already installed.

## Step 2 — Run create_kb.py

From the repo root, once:

```
python bedrock/create_kb.py
```

It takes several minutes (KB creation + ingestion). Do not stop it.
Re-running it is safe — it reuses anything it already created.

**What you should see, in order:**

```
[1/5] S3 Vectors bucket: support-ticket-vectors-071026217471
  Bucket created.              (or "already exists — reusing it")
  Index: insurance-sops-titan-1024 (1024 dimensions, cosine, float32)
  Index created.
[2/5] IAM service role: BedrockInsuranceKbRole
  Role created. Waiting 15s for IAM to propagate...
[3/5] Knowledge Base: insurance-sops-kb
  KB created: <kb-id> — waiting for it to become available...
  KB is AVAILABLE: <kb-id>
[4/5] Data source: insurance-sops-s3 (S3 bucket support-ticket-sops-071026217471, sops.csv)
  Data source created: <data-source-id>
[5/5] Ingestion job — syncing sops.csv into the vector index...
  Job started: <job-id>
  Job finished with status: COMPLETE
  Statistics: {'numberOfDocumentsScanned': 1, 'numberOfNewDocumentsIndexed': 1, 'numberOfDocumentsFailed': 0, ...}
  Ingestion COMPLETE — 0 documents failed.

Done — Knowledge Base is ready.
  KB ID: <kb-id>
  Data source ID: <data-source-id>
  IDs saved to: bedrock/kb.json
Next: python bedrock/test_kb.py
```

Note: the ingestion counts **1 document** — that is correct. The one
document is the single `sops.csv` file. The 100 SOPs / 200 scenarios are
inside it; Bedrock chunks the CSV into ~300-token pieces during ingestion.

## Step 3 — Test it

```
python bedrock/test_kb.py
```

Expected: an answer about filing a water damage claim on a home policy,
with steps, plus citations pointing at `s3://support-ticket-sops-071026217471/sops.csv`.

Try a second question too:

```
python bedrock/test_kb.py "How do I renew a commercial title policy?"
```

## If role creation is denied (the likely snag)

`bedrock-dev` has `AmazonBedrockFullAccess` + `AmazonS3FullAccess`, but
**not** `iam:CreateRole`, `iam:PutRolePolicy` or `iam:PassRole` — those are
IAM permissions, not Bedrock/S3 permissions. This account also has
organisation policies that explicitly deny some actions for IAM users
(the same kind of deny that blocked the FTU form for `bedrock-dev`).

So `create_kb.py` may stop at step [2/5] with:

```
ERROR: bedrock-dev is NOT allowed to create IAM roles in this account (AccessDenied).
```

**Fallback — create the role once as the account owner, in CloudShell**
(on the other computer / console, Sydney region, signed in as the owner):

```bash
# 1. Trust policy — save as kb-trust.json
cat > kb-trust.json <<'EOF'
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Service": "bedrock.amazonaws.com"},
    "Action": "sts:AssumeRole",
    "Condition": {
      "StringEquals": {"aws:SourceAccount": "071026217471"},
      "ArnLike": {"aws:SourceArn": "arn:aws:bedrock:ap-southeast-2:071026217471:knowledge-base/*"}
    }
  }]
}
EOF

# 2. Permissions policy — save as kb-permissions.json
cat > kb-permissions.json <<'EOF'
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "EmbedWithTitanV2",
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": "arn:aws:bedrock:ap-southeast-2::foundation-model/amazon.titan-embed-text-v2:0"
    },
    {
      "Sid": "ReadSopsBucket",
      "Effect": "Allow",
      "Action": ["s3:ListBucket", "s3:GetObject"],
      "Resource": [
        "arn:aws:s3:::support-ticket-sops-071026217471",
        "arn:aws:s3:::support-ticket-sops-071026217471/*"
      ]
    },
    {
      "Sid": "WriteVectors",
      "Effect": "Allow",
      "Action": ["s3vectors:PutVectors", "s3vectors:GetVectors", "s3vectors:DeleteVectors", "s3vectors:QueryVectors", "s3vectors:GetIndex"],
      "Resource": "arn:aws:s3vectors:ap-southeast-2:071026217471:bucket/support-ticket-vectors-071026217471/index/insurance-sops-titan-1024"
    }
  ]
}
EOF

# 3. Create the role and attach the policy
aws iam create-role --role-name BedrockInsuranceKbRole \
  --assume-role-policy-document file://kb-trust.json
aws iam put-role-policy --role-name BedrockInsuranceKbRole \
  --policy-name insurance-kb-access --policy-document file://kb-permissions.json
```

**Then re-run the script in the Codespace with the role ARN:**

```
KB_ROLE_ARN=arn:aws:iam::071026217471:role/BedrockInsuranceKbRole python bedrock/create_kb.py
```

The script will skip role creation and use that role.

**If `CreateKnowledgeBase` itself is denied** (step [3/5]), the most
likely cause is the same gap one level up: `bedrock-dev` lacks
`iam:PassRole` on the KB role. `PassRole` is not part of
`AmazonBedrockFullAccess`. Fix: the owner adds `iam:PassRole` for
`arn:aws:iam::071026217471:role/BedrockInsuranceKbRole` to `bedrock-dev`,
or the owner runs `create_kb.py` from CloudShell instead.

## Other errors you might see

| Error | Likely cause | Fix |
|---|---|---|
| `ValidationException` naming the index on `CreateKnowledgeBase` | Mixed identifiers in `s3VectorsConfiguration` | The script passes `indexArn` alone, which is valid — report the exact message if it still fails |
| Ingestion `FAILED` with S3 access errors | KB role cannot list/read the sops bucket | Check the `ReadSopsBucket` policy above; the bucket must be in the same account |
| Ingestion `COMPLETE` but `numberOfDocumentsFailed` > 0 | Bad file / unsupported type | Read the `failureReasons` printed by the script |
| `RetrieveAndGenerate` fails mentioning the model ARN | The inference-profile ARN format | Edit `MODEL_ARN` in `test_kb.py` to the profile ID `"au.anthropic.claude-sonnet-4-6"` and re-run |
| `ResourceNotFoundException: Model use case details have not been submitted` | FTU form not yet effective for this caller | Wait 15 minutes from the form submission and retry — the form was submitted on 2026-12-03 and Sonnet 4.6 already answered from the Codespace |

## Step 4 — Delete everything after the demo (protect the $100 credit)

S3 Vectors has no idle floor, but delete the Day 3 resources the same day
anyway, then check Cost Explorer the next day. From the repo root:

```
python bedrock/delete_kb.py
```

It deletes, in order: the data source, the Knowledge Base, the vector
index, the vector bucket, `sops.csv` and the S3 data bucket. It does
**not** delete the IAM role (so Day 3 can be re-run); delete the role by
hand in the console if you never need it again.

Do **not** commit `bedrock/kb.json` (it holds live resource IDs) or `.env`.
Add `bedrock/kb.json` to `.gitignore` if it is not there already.

## API uncertainties (checked offline, not yet run live)

Verified against the boto3 1.44.18 service models shipped locally
(no live AWS calls were made while preparing these scripts):

- `create_knowledge_base`: `name`, `roleArn`, `knowledgeBaseConfiguration`
  (`type: "VECTOR"`, `vectorKnowledgeBaseConfiguration.embeddingModelArn`,
  `bedrockEmbeddingModelConfiguration: {dimensions: 1024, embeddingDataType: "FLOAT32"}`),
  `storageConfiguration` (`type: "S3_VECTORS"`, `s3VectorsConfiguration.indexArn`) — all confirmed.
- `create_data_source`: `knowledgeBaseId`, `name`, `dataDeletionPolicy`,
  `dataSourceConfiguration` (`type: "S3"`, `s3Configuration: {bucketArn, bucketOwnerAccountId, inclusionPrefixes}`),
  `vectorIngestionConfiguration.chunkingConfiguration` (`FIXED_SIZE`, `maxTokens`, `overlapPercentage`) — all confirmed.
- `start_ingestion_job` / `get_ingestion_job`: `knowledgeBaseId`, `dataSourceId`,
  `ingestionJobId`, `clientToken` — all confirmed.
- `retrieve_and_generate`: `input.text`, `retrieveAndGenerateConfiguration`
  (`type: "KNOWLEDGE_BASE"`, `knowledgeBaseConfiguration: {knowledgeBaseId, modelArn, retrievalConfiguration, generationConfiguration}`) — all confirmed.
- `s3vectors` `create_index`: `dataType` must be `"float32"`, `distanceMetric`
  is lowercase `"cosine"` / `"euclidean"` in this boto3 version — the scripts
  use lowercase `"cosine"`.
- **Not yet proven live:** (1) Titan Text Embeddings V2 availability in
  `ap-southeast-2` — the task states it is supported there, but it has not
  been invoked from this account yet; if ingestion fails with a model
  error, that is the first thing to check. (2) The exact inference-profile
  ARN accepted by `RetrieveAndGenerate` — the scripts use
  `arn:aws:bedrock:ap-southeast-2:071026217471:inference-profile/au.anthropic.claude-sonnet-4-6`
  (the standard account-scoped profile ARN pattern); the profile-ID
  fallback is documented above. (3) Whether `bedrock-dev` can create the
  IAM role at all — see the fallback above; this is the single biggest
  live risk. (4) `list_data_sources` response shape — the scripts read
  `dataSourceSummaries[].name` / `dataSourceId`; if the local boto3 in
  the Codespace is much older than 1.44, update boto3 first
  (`pip install -U boto3`).
