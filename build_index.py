"""Build the FAISS index ONCE, in small batches, then save it.
INSURANCE version (Canada, non-life / title insurance).

Why this file exists:
- Gemini's free tier allows only 100 embedding requests per minute.
- We have ~200 SOP chunks. Embedding them all at once in app.py
  blows past that limit every time (429 RESOURCE_EXHAUSTED).
- So: build the index ONCE here, in batches of 40 chunks, with a
  35-second pause between batches. That stays under 100/minute.
- After this finishes, app.py and agent.py just LOAD the saved index
  and never call the embedding API again (except for your one question).

Run once, from the repo root:
    python build_index.py
It takes about 3 minutes. Do not run app.py/agent.py while it runs.
If sops.csv ever changes, delete the faiss_index/ folder and run this again.
"""

import csv
import time
from pathlib import Path

from dotenv import load_dotenv
from langchain_community.vectorstores import FAISS
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

EMBEDDING_MODEL = "models/gemini-embedding-001"
BATCH_SIZE = 40        # chunks per embedding batch — well under 100/minute
PAUSE_SECONDS = 35     # pause between batches, so the per-minute quota resets

HERE = Path(__file__).parent
SOPS_CSV = HERE / "sops.csv"
FAISS_INDEX_DIR = HERE / "faiss_index"


def load_sop_documents():
    """Read sops.csv and group rows by sop_id into one document per SOP."""
    grouped = {}
    with open(SOPS_CSV, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            source = f"{row['sop_id']} — {row['sop_title']}"
            scenario = (
                f"Scenario: {row['scenario_title']} | "
                f"Trigger: {row['symptom_or_trigger']} | "
                f"Cause: {row['cause_or_context']} | "
                f"Steps: {row['steps']} | "
                f"Do not: {row['do_not']} | "
                f"Resolved when: {row['resolution_criteria']}"
            )
            if source not in grouped:
                grouped[source] = (
                    f"{source} | Product: {row['product_line']} | "
                    f"Category: {row['category']}\n"
                )
            grouped[source] += scenario + "\n"
    if not grouped:
        raise SystemExit(f"No SOP rows found in {SOPS_CSV}")
    return [{"source": s, "text": t} for s, t in grouped.items()]


def main() -> None:
    load_dotenv()
    docs = load_sop_documents()
    splitter = RecursiveCharacterTextSplitter(chunk_size=800, chunk_overlap=100)
    texts, metadatas = [], []
    for doc in docs:
        for chunk in splitter.split_text(doc["text"]):
            texts.append(chunk)
            metadatas.append({"source": doc["source"]})
    print(f"{len(texts)} chunks from {len(docs)} SOPs.")
    print(f"Embedding in batches of {BATCH_SIZE}, pausing {PAUSE_SECONDS}s between batches.")
    print("This takes about 3 minutes. Please wait — do not stop it.")

    embeddings = GoogleGenerativeAIEmbeddings(model=EMBEDDING_MODEL)
    text_embeddings = []  # list of (text, vector) pairs
    for i in range(0, len(texts), BATCH_SIZE):
        batch = texts[i:i + BATCH_SIZE]
        batch_no = i // BATCH_SIZE + 1
        total_batches = (len(texts) + BATCH_SIZE - 1) // BATCH_SIZE
        print(f"Batch {batch_no}/{total_batches}: embedding {len(batch)} chunks...")
        vectors = embeddings.embed_documents(batch)
        text_embeddings.extend(zip(batch, vectors))
        if i + BATCH_SIZE < len(texts):
            print(f"Pausing {PAUSE_SECONDS}s for the quota to reset...")
            time.sleep(PAUSE_SECONDS)

    store = FAISS.from_embeddings(text_embeddings, embeddings, metadatas=metadatas)
    store.save_local(str(FAISS_INDEX_DIR))
    print(f"Done — index saved to {FAISS_INDEX_DIR}/ with {len(texts)} chunks.")
    print("Now run: python app.py --question \"How do I file a water damage claim on a home policy?\"")


if __name__ == "__main__":
    main()
