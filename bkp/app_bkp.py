"""Day 1 — Local RAG prototype: Support Ticket Intelligence Assistant.

Ask a support question, get an answer ONLY from the SOPs in sops/,
with the SOP file named as the citation. If no SOP covers the question,
it says so instead of inventing an answer.

Setup (in a Codespace created from your support-ticket-assistant repo):
    pip install -r requirements.txt
    # put your Gemini key in a .env file in this folder:
    #   GOOGLE_API_KEY=your-key-here
    python app_day1.py --question "How do I reset my password?"
    # or run with no arguments for an interactive prompt (type exit to stop)

High-level concepts used here (what / why, no deep theory yet):
- LLM = the brain that writes the answer.
- Embedding = turning text into numbers so meaning can be compared.
- Vector search = finding the SOP chunk most similar to the question.
- RAG = answer from your docs, not from the model's memory.
- Chunking = cutting long SOPs into small pieces so search works.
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
from langchain_text_splitters import RecursiveCharacterTextSplitter

# Model id Anish already tested on 2026-11-24 (Gemini free tier).
# If Google renames it, change this ONE line and nothing else.
MODEL_NAME = "gemini-3.5-flash-lite"
EMBEDDING_MODEL = "models/gemini-embedding-001"

HERE = Path(__file__).parent
SOPS_DIR = HERE / "sops"

SYSTEM_PROMPT = """You are a support assistant. Answer ONLY from the SOP text given below.
- If the SOPs contain the answer, give the steps in short plain words.
- Always end with: Source: <the SOP file name, e.g. SOP-01-password-reset.md>
- If the SOPs do NOT contain the answer, say exactly:
  "Not found in the SOPs — please raise a ticket."
  and do not guess.

SOPs:
{context}

Question: {question}
"""


def load_sop_documents():
    """Read every .md file in sops/; keep the file name as the source."""
    docs = []
    for path in sorted(SOPS_DIR.glob("*.md")):
        docs.append({"source": path.name, "text": path.read_text(encoding="utf-8")})
    if not docs:
        raise SystemExit(f"No SOP files found in {SOPS_DIR}")
    return docs


def build_chain():
    load_dotenv()
    if not os.getenv("GOOGLE_API_KEY"):
        raise SystemExit(
            "GOOGLE_API_KEY is missing. Add it to a .env file in this folder "
            "(GOOGLE_API_KEY=your-key-here). The key is never committed — "
            ".env is git-ignored."
        )
    docs = load_sop_documents()
    splitter = RecursiveCharacterTextSplitter(chunk_size=800, chunk_overlap=100)
    texts, metadatas = [], []
    for doc in docs:
        for chunk in splitter.split_text(doc["text"]):
            texts.append(chunk)
            metadatas.append({"source": doc["source"]})
    embeddings = GoogleGenerativeAIEmbeddings(model=EMBEDDING_MODEL)
    store = FAISS.from_texts(texts, embeddings, metadatas=metadatas)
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
    parser = argparse.ArgumentParser(description="Day 1 RAG prototype")
    parser.add_argument("--question", help="Ask one question and exit")
    args = parser.parse_args()

    chain = build_chain()
    print("Day 1 RAG ready — answers come only from the 5 SOPs.")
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
