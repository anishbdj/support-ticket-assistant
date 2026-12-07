"""Day 1 — Local RAG prototype: Support Ticket Intelligence Assistant.
INSURANCE version (Canada, non-life / title insurance).

Ask a support question, get an answer ONLY from the SOPs in sops.csv,
with the SOP id and title named as the citation. If no SOP covers the
question, it says so instead of inventing an answer.

Setup (in the Codespace, from the repo root):
    pip install -r requirements.txt
    # put your Gemini key in a .env file in this folder:
    #   GOOGLE_API_KEY=your-key-here
    python app.py --question "How do I file a water damage claim on a home policy?"
    # or run with no arguments for an interactive prompt (type exit to stop)

What changed from the IT-support version:
- SOPs are no longer .md files in sops/. They are ONE csv file, sops.csv.
- sops.csv has 100 SOPs (SOP-001..SOP-100), 2 scenario rows each = 200 rows.
- The citation is now "SOP-042 — <sop title>", not a .md file name.
- Chunking lives in build_index.py, not here: it groups the rows by
  sop_id, splits each grouped document into 800-character chunks with
  100 overlap, embeds them, and saves the FAISS index to faiss_index/.
  This file only LOADS that saved index — it never reads sops.csv.

High-level concepts used here (what / why, no deep theory yet):
- LLM = the brain that writes the answer.
- Embedding = turning text into numbers so meaning can be compared.
- Vector search = finding the SOP scenario most similar to the question.
- RAG = answer from your docs, not from the model's memory.
"""

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_community.vectorstores import FAISS
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnablePassthrough
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

# Model id Anish already tested (Gemini free tier).
# If Google renames it, change this ONE line and nothing else.
MODEL_NAME = "gemini-3.5-flash-lite"
EMBEDDING_MODEL = "models/gemini-embedding-001"

HERE = Path(__file__).parent
FAISS_INDEX_DIR = HERE / "faiss_index"

SYSTEM_PROMPT = """You are a support assistant for a Canadian insurance application. Answer ONLY from the SOP text given below.
- If the SOPs contain the answer, give the steps in short plain words.
- Always end with: Source: <the SOP id and title, e.g. SOP-042 — Owner Policy Not Issuing After Closing>
- If the SOPs do NOT contain the answer, say exactly:
  "Not found in the SOPs — please raise a ticket."
  and do not guess.

SOPs:
{context}

Question: {question}
"""


def build_chain():
    load_dotenv()
    if not os.getenv("GOOGLE_API_KEY"):
        raise SystemExit(
            "GOOGLE_API_KEY is missing. Add it to a .env file in this folder "
            "(GOOGLE_API_KEY=your-key-here). The key is never committed — "
            ".env is git-ignored."
        )
    # Chunking lives in build_index.py — this file only loads the index
    # that build_index.py already built and saved.
    embeddings = GoogleGenerativeAIEmbeddings(model=EMBEDDING_MODEL)
    # Load the saved FAISS index — do NOT embed here.
    # Embedding ~200 chunks at once hits Gemini's free-tier limit of
    # 100 embedding requests per minute (429 error). The index is built
    # ONCE, in small batches, by build_index.py — run that first.
    # If sops.csv ever changes, delete faiss_index/ and re-run build_index.py.
    if not FAISS_INDEX_DIR.exists():
        raise SystemExit(
            "Saved FAISS index not found. Build it first (takes ~3 minutes):\n"
            "    python build_index.py\n"
            "Then run app.py again."
        )
    store = FAISS.load_local(
        str(FAISS_INDEX_DIR), embeddings, allow_dangerous_deserialization=True
    )
    retriever = store.as_retriever(search_kwargs={"k": 3})

    llm = ChatGoogleGenerativeAI(model=MODEL_NAME, temperature=0)
    prompt = ChatPromptTemplate.from_template(SYSTEM_PROMPT)

    def format_docs(retrieved):
        return "\n\n".join(
            f"[{d.metadata['source']}]\n{d.page_content}" for d in retrieved
        )

    chain = (
        {"context": retriever | format_docs, "question": RunnablePassthrough()}
        | prompt
        | llm
        | StrOutputParser()
    )
    return chain


def main() -> None:
    parser = argparse.ArgumentParser(description="Day 1 RAG prototype — insurance version")
    parser.add_argument("--question", help="Ask one question and exit")
    args = parser.parse_args()

    chain = build_chain()
    print("Day 1 RAG ready — answers come only from the 100 SOPs in sops.csv.")
    if args.question:
        print(chain.invoke(args.question))
        return
    while True:
        question = input("\nAsk a support question (or type exit): ").strip()
        if question.lower() in {"exit", "quit"}:
            break
        if question:
            print("\n" + chain.invoke(question))


if __name__ == "__main__":
    main()
