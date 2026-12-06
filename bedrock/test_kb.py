"""Day 3 — Test the Knowledge Base with OUR OWN citation logic.
Retrieve + Converse, instead of RetrieveAndGenerate.

Why this file exists:
- Bedrock DOES chunk sops.csv during the sync (300 tokens per chunk,
  20% overlap). That chunking happens INSIDE AWS — there is no chunking
  code in our repo for Day 3, because the sync does it.
- RetrieveAndGenerate hides everything: it retrieves the top chunks,
  sends them to Claude, and writes the citation itself — and its
  citation is only the FILE (sops.csv), not the SOP inside it.
- So here we split the job into the same 3 steps Day 1 did in code:
    1. Retrieve  -> ask the KB for the top 3 chunks (Bedrock embeds the
                    question with Titan and searches the S3 Vectors index)
    2. Our code  -> read the SOP ID out of each chunk's text
                    (chunks are raw CSV rows: "SOP-041,Water damage...")
    3. Converse  -> send those 3 chunks + the question to Claude
                    Sonnet 4.6, with the same grounded prompt as Day 1,
                    and print "Source: SOP-xxx — <title>" ourselves.

No S3 file changes, no re-sync. The KB and its vectors are already
correct — only the way we ask it changes.

Run from the repo root:
    python bedrock/test_kb_retrieve.py
    python bedrock/test_kb_retrieve.py --question "How do I renew a commercial title policy?"
"""

import argparse
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
import boto3

REGION = "ap-southeast-2"
MODEL_ID = "au.anthropic.claude-sonnet-4-6"
HERE = Path(__file__).parent
KB_JSON = HERE / "kb.json"

SYSTEM_PROMPT = """You are a support assistant. Answer ONLY from the SOP chunks below.
If the answer is not in the chunks, say exactly:
Not found in the SOPs — please raise a ticket.
Do not use any other knowledge. Be concise and give the steps."""

# Bedrock chunks sops.csv as raw CSV rows, NOT as our Day 1 grouped
# documents — so a chunk looks like:
#   "SOP-041,Water damage claim handling,Home Insurance,Claims,..."
# There is no "SOP-041 — <title>" header in it. Find the SOP ID
# anywhere in the text, and take the title from the next CSV field.
SOP_RE = re.compile(r"SOP-(\d{3})")


def extract_source(text: str) -> str:
    m = SOP_RE.search(text)
    if not m:
        return "sops.csv"
    sop_id = f"SOP-{m.group(1)}"
    # Title is the field right after the SOP ID in the CSV row.
    tail = text[m.end():].lstrip(", \n")
    title = tail.split(",")[0].strip().strip('"')
    return f"{sop_id} — {title}" if title else sop_id


def get_kb_id() -> str:
    env_id = os.getenv("KB_ID")
    if env_id:
        return env_id
    if KB_JSON.exists():
        return json.loads(KB_JSON.read_text())["knowledgeBaseId"]
    raise SystemExit("KB ID not found. Run python bedrock/create_kb.py first.")


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--question",
        default="How do I file a water damage claim on a home policy?",
    )
    args = parser.parse_args()
    kb_id = get_kb_id()

    runtime = boto3.client("bedrock-agent-runtime", region_name=REGION)

    # STEP 1 — Retrieve: top 3 chunks from the Knowledge Base.
    # This is the Bedrock equivalent of Day 1's retriever (k=3).
    print(f"KB ID: {kb_id}")
    print(f"Question: {args.question}\n")
    resp = runtime.retrieve(
        knowledgeBaseId=kb_id,
        retrievalQuery={"text": args.question},
        retrievalConfiguration={
            "vectorSearchConfiguration": {"numberOfResults": 3}
        },
    )
    results = resp.get("retrievalResults", [])
    if not results:
        print("Not found in the SOPs — please raise a ticket.")
        return

    # STEP 2 — Our code: pull the SOP ID out of each chunk's text,
    # and build the context Claude will answer from.
    chunks, sources = [], []
    for r in results:
        text = r["content"]["text"]
        chunks.append(text)
        sources.append(extract_source(text))
        # Show the raw chunk, so you can see exactly what Bedrock returned.
        print(f"  Raw chunk (first 200 chars): {text[:200]!r}\n")
    print("Retrieved chunks from:")
    for s in sources:
        print(f"  - {s}")
    print()

    # STEP 3 — Converse: send the 3 chunks + question to Claude,
    # with the same grounded prompt as Day 1.
    context = "\n\n---\n\n".join(chunks)
    bedrock = boto3.client("bedrock-runtime", region_name=REGION)
    reply = bedrock.converse(
        modelId=MODEL_ID,
        system=[{"text": SYSTEM_PROMPT}],
        messages=[{
            "role": "user",
            "content": [{"text": f"SOP chunks:\n{context}\n\nQuestion: {args.question}"}],
        }],
        inferenceConfig={"temperature": 0, "maxTokens": 800},
    )
    answer = reply["output"]["message"]["content"][0]["text"]
    print("Answer:")
    print(answer)
    print()
    # Our citation, per SOP — not per file.
    print(f"Source: {sources[0]}")


if __name__ == "__main__":
    main()
