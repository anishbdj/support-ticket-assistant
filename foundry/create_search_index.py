"""Foundry — Create the Azure AI Search index and upload the SOPs.
INSURANCE version (Canada, non-life / title insurance).

WHERE THE DATA COMES FROM — read this first:
  - This script reads sops.csv from LOCAL DISK, at the repo root
    (HERE.parent / "sops.csv"). That file is already in the repo —
    100 SOPs, 2 scenario rows each = 200 rows. No download, no S3,
    no Azure storage involved at this step.
  - It uploads those 200 rows into AZURE AI SEARCH (Foundry IQ),
    service support-ticket-search, Free tier, index "insurance-sops".
  - foundry/agent.py does NOT read sops.csv. It only searches the
    index this script creates. So run this script once, before
    running foundry/agent.py for the first time, and again only if
    sops.csv changes.

WHAT IT CREATES IN AZURE:
  - Index "insurance-sops" (from AZURE_SEARCH_INDEX in .env).
    Fields: id (key), sop_id, sop_title, product_line, category,
    scenario_title, content (the searchable SOP text).
  - One document per sops.csv row (200 documents). Document id is
    "SOP-001-1", "SOP-001-2", ... — SOP id + scenario number, so
    re-running the script replaces the same 200 documents instead
    of duplicating them.

COST:
  - Azure AI Search, Free tier: $0 (50 MB, 3 indexes).
  - No model call is made here — no GPT-4.1-mini tokens, so no
    per-token charge. Creating the index and uploading documents
    is free on this tier.

PREREQUISITES (already done 2026-12-08):
  - Foundry project 'support-ticket-assistant', East US 2.
  - Azure AI Search service 'support-ticket-search', Free tier,
    Central US.
  - .env at the repo root with AZURE_SEARCH_ENDPOINT and
    AZURE_SEARCH_API_KEY (never committed — .env is git-ignored).

Run from the repo root, in the .venv:
    python foundry/create_search_index.py

Expected output: "Uploaded 200 documents to index 'insurance-sops'".
"""

import csv
import os
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv
from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    SearchIndex,
    SearchField,
    SearchFieldDataType,
    SimpleField,
    SearchableField,
)

HERE = Path(__file__).parent
SOPS_CSV = HERE.parent / "sops.csv"


def build_documents():
    """Read sops.csv from local disk; one document per scenario row."""
    if not SOPS_CSV.exists():
        raise SystemExit(f"sops.csv not found at {SOPS_CSV}. Run from the repo root.")
    documents = []
    per_sop = Counter()
    with open(SOPS_CSV, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            sop_id = row["sop_id"].strip()
            per_sop[sop_id] += 1
            # content = everything the agent needs to answer from.
            content = (
                f"Scenario: {row['scenario_title']}\n"
                f"Symptom or trigger: {row['symptom_or_trigger']}\n"
                f"Cause or context: {row['cause_or_context']}\n"
                f"Steps: {row['steps']}\n"
                f"Do not: {row['do_not']}\n"
                f"Resolution criteria: {row['resolution_criteria']}"
            )
            documents.append({
                "id": f"{sop_id}-{per_sop[sop_id]}",
                "sop_id": sop_id,
                "sop_title": row["sop_title"],
                "product_line": row["product_line"],
                "category": row["category"],
                "scenario_title": row["scenario_title"],
                "content": content,
            })
    return documents


def main():
    load_dotenv()
    endpoint = os.getenv("AZURE_SEARCH_ENDPOINT")
    api_key = os.getenv("AZURE_SEARCH_API_KEY")
    index_name = os.getenv("AZURE_SEARCH_INDEX", "insurance-sops")
    if not endpoint or not api_key:
        raise SystemExit(
            "Missing from .env: AZURE_SEARCH_ENDPOINT and/or "
            "AZURE_SEARCH_API_KEY. Add them from the "
            "support-ticket-search service in the portal, then re-run."
        )

    documents = build_documents()
    print(f"Read {len(documents)} SOP scenario rows from local disk: {SOPS_CSV}")

    credential = AzureKeyCredential(api_key)
    index_client = SearchIndexClient(endpoint, credential)

    # Create the index if it does not exist yet; reuse it if it does.
    # Field names match what foundry/agent.py searches:
    #   select=["sop_id", "sop_title", "content"]
    fields = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True),
        SearchableField(name="sop_id", type=SearchFieldDataType.String, filterable=True),
        SearchableField(name="sop_title", type=SearchFieldDataType.String),
        SearchableField(name="product_line", type=SearchFieldDataType.String, filterable=True),
        SearchableField(name="category", type=SearchFieldDataType.String, filterable=True),
        SearchableField(name="scenario_title", type=SearchFieldDataType.String),
        SearchableField(name="content", type=SearchFieldDataType.String),
    ]
    existing = [name for name in index_client.list_index_names()]
    if index_name in existing:
        print(f"Index '{index_name}' already exists — reusing it.")
    else:
        index_client.create_index(SearchIndex(name=index_name, fields=fields))
        print(f"Created index '{index_name}'.")

    # Upload in batches of 100. Document ids are stable
    # (SOP-001-1, SOP-001-2, ...), so a re-run replaces, not duplicates.
    search_client = SearchClient(endpoint, index_name, credential)
    for start in range(0, len(documents), 100):
        batch = documents[start:start + 100]
        result = search_client.upload_documents(batch)
        failed = [r for r in result if not r.succeeded]
        if failed:
            raise SystemExit(f"Upload failed for {len(failed)} documents in batch starting at {start}.")
    print(f"Uploaded {len(documents)} documents to index '{index_name}'.")
    print("Next: python foundry/agent.py --question \"How do I file a water damage claim on a home policy?\"")


if __name__ == "__main__":
    main()
