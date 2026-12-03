"""Day 2 — Agent: Support Ticket Intelligence Assistant.
INSURANCE version (Canada, non-life / title insurance).

Day 1 (app.py) could only answer from the SOPs.
Day 2 adds two tools, and the agent picks which tool to use:

  Tool A — SOP search (same RAG as Day 1, now from sops.csv)
  Tool B — SQL on tickets.db (the 100 insurance tickets)
  Plus — Triage: read a new ticket text and suggest
           category, priority, related SOP, and a draft reply.

How to run (in the Codespace, from the repo root):
    python load_tickets.py          # first, if tickets.db does not exist yet
    python agent.py --question "How many High priority Claims tickets are Open?"
    python agent.py --triage "My home policy renewal was not generated"
    python agent.py                 # interactive: type a question, or exit

What changed from the IT-support version:
- SOPs come from sops.csv (100 SOPs, 200 scenarios), not sops/*.md.
  Each SOP's scenarios are grouped into one document, then split into
  800-character chunks with 100 overlap — the splitter is KEPT, for learning.
- tickets.csv has a product_line column; related_sop is SOP-001..SOP-100.
- Categories are now insurance categories (Claims, Underwriting,
  Policy Issuance, Endorsements, Billing, Documents, Portal,
  Integration, Renewals, Cancellations).
- The SELECT-only SQL guardrail is UNCHANGED.

High-level concepts used here (what / why, no deep theory yet):
- Agent = the LLM decides which tool to use, then uses it.
- Tool = a plain Python function the agent can call.
  The LLM never touches the database directly — it only
  writes the SQL text, and our code runs it.
- Router = a small LLM call that returns one word:
  "sop", "tickets", or "triage". That one word decides the tool.
- Guardrail = the SQL tool only allows SELECT. Anything else
  is refused before it runs. No INSERT / UPDATE / DELETE, ever.
"""

import argparse
import csv
import os
import re
import sqlite3
from pathlib import Path

from dotenv import load_dotenv
from langchain_community.vectorstores import FAISS
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

MODEL_NAME = "gemini-3.5-flash-lite"
EMBEDDING_MODEL = "models/gemini-embedding-001"

HERE = Path(__file__).parent
SOPS_CSV = HERE / "sops.csv"
FAISS_INDEX_DIR = HERE / "faiss_index"
DB_PATH = HERE / "tickets.db"

# The tickets table, exactly as load_tickets.py creates it.
# The LLM is only ever shown this schema — never the whole database.
TABLE_SCHEMA = """Table: tickets
Columns: ticket_id, title, category, priority, status, description, related_sop, product_line
Categories: Policy Issuance, Underwriting, Claims, Endorsements, Billing, Documents, Portal, Integration, Renewals, Cancellations
Priorities: High, Medium, Low
Statuses: Open, In Progress, Resolved, Closed
Product lines: Title Insurance - Residential, Title Insurance - Commercial, Home Insurance, Condo and Tenant Insurance, Auto Insurance, Commercial Property Insurance, General Liability Insurance, Cross-Product - Policy Administration
Related SOP: SOP-001 to SOP-100
"""

SOP_SYSTEM_PROMPT = """You are a support assistant for a Canadian insurance application. Answer ONLY from the SOP text given below.
- If the SOPs contain the answer, give the steps in short plain words.
- Always end with: Source: <the SOP id and title, e.g. SOP-042 — Owner Policy Not Issuing After Closing>
- If the SOPs do NOT contain the answer, say exactly:
  "Not found in the SOPs — please raise a ticket."
  and do not guess.

SOPs:
{context}

Question: {question}
"""

SQL_SYSTEM_PROMPT = """Write ONE SQLite query for the question below.
Use only this schema:
{schema}
Rules:
- SELECT only. Never INSERT, UPDATE, DELETE, DROP, or ALTER.
- Query the table `tickets` only.
- Return at most 20 rows (use LIMIT 20).
- Answer with the SQL query only — no explanation, no markdown, no backticks.

Question: {question}
"""

TRIAGE_SYSTEM_PROMPT = """You are a support ticket triage assistant for a Canadian insurance application.
Read the new ticket text below and answer in exactly this format, one line each:
Category: <one of Policy Issuance, Underwriting, Claims, Endorsements, Billing, Documents, Portal, Integration, Renewals, Cancellations>
Priority: <one of High, Medium, Low>
Related SOP: <one of SOP-001 to SOP-100 with its title, or None>
Draft reply: <one short polite reply, asking for any missing detail, never promising a fix time>

Ticket text: {text}
"""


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


def build_sop_retriever():
    """Same RAG index as Day 1: group, chunk, embed, FAISS, top 3 chunks."""
    docs = load_sop_documents()
    splitter = RecursiveCharacterTextSplitter(chunk_size=800, chunk_overlap=100)
    texts, metadatas = [], []
    for doc in docs:
        for chunk in splitter.split_text(doc["text"]):
            texts.append(chunk)
            metadatas.append({"source": doc["source"]})
    embeddings = GoogleGenerativeAIEmbeddings(model=EMBEDDING_MODEL)
    # Load the saved FAISS index — do NOT embed here.
    # Embedding ~200 chunks at once hits Gemini's free-tier limit of
    # 100 embedding requests per minute (429 error). The index is built
    # ONCE, in small batches, by build_index.py — run that first.
    if not FAISS_INDEX_DIR.exists():
        raise SystemExit(
            "Saved FAISS index not found. Build it first (takes ~3 minutes):\n"
            "    python build_index.py\n"
            "Then run agent.py again."
        )
    store = FAISS.load_local(
        str(FAISS_INDEX_DIR), embeddings, allow_dangerous_deserialization=True
    )
    return store.as_retriever(search_kwargs={"k": 3})


def check_key_and_db():
    """Stop early with a plain message if the key or tickets.db is missing."""
    load_dotenv()
    if not os.getenv("GOOGLE_API_KEY"):
        raise SystemExit(
            "GOOGLE_API_KEY is missing. Add it to a .env file in this folder "
            "(GOOGLE_API_KEY=your-key-here). The key is never committed — "
            ".env is git-ignored."
        )
    if not DB_PATH.exists():
        raise SystemExit(
            "tickets.db not found. Run this first, then run agent.py again:\n"
            "    python load_tickets.py"
        )


def route_question(llm, question):
    """Router: ask the LLM for ONE word — sop, tickets, or triage."""
    prompt = ChatPromptTemplate.from_template(
        "Decide which tool answers this support question.\n"
        "Answer with exactly one word, nothing else.\n"
        "- sop: the question asks HOW to do something (steps, fix, issue, process)\n"
        "- tickets: the question asks ABOUT existing tickets (how many, list, which ones)\n"
        "- triage: the question is a NEW problem being reported for the first time\n\n"
        "Question: {question}"
    )
    answer = (prompt | llm | StrOutputParser()).invoke({"question": question})
    word = answer.strip().lower()
    if "ticket" in word:
        return "tickets"
    if "triage" in word:
        return "triage"
    return "sop"


def search_sops(llm, retriever, question):
    """Tool A — SOP search: retrieve 3 chunks, answer only from them."""
    retrieved = retriever.invoke(question)
    context = "\n\n".join(
        f"[{d.metadata['source']}]\n{d.page_content}" for d in retrieved
    )
    prompt = ChatPromptTemplate.from_template(SOP_SYSTEM_PROMPT)
    chain = prompt | llm | StrOutputParser()
    return chain.invoke({"context": context, "question": question})


def query_tickets(llm, question):
    """Tool B — SQL: LLM writes ONE SELECT, our code checks it, then runs it."""
    prompt = ChatPromptTemplate.from_template(SQL_SYSTEM_PROMPT)
    chain = prompt | llm | StrOutputParser()
    sql = chain.invoke({"schema": TABLE_SCHEMA, "question": question}).strip()
    # Strip any markdown fences the model may have added, just in case.
    sql = re.sub(r"^```sql\s*|^```\s*|```$", "", sql, flags=re.MULTILINE).strip()
    # Guardrail: SELECT only, tickets table only.
    if not sql.lower().startswith("select"):
        return f"Refused — the agent tried to run a non-SELECT query:\n{sql}"
    if "tickets" not in sql.lower():
        return f"Refused — the query does not use the tickets table:\n{sql}"
    conn = sqlite3.connect(DB_PATH)
    try:
        cursor = conn.execute(sql)
        columns = [d[0] for d in cursor.description]
        rows = cursor.fetchall()
    except sqlite3.Error as e:
        return f"SQL error: {e}\nQuery was:\n{sql}"
    finally:
        conn.close()
    if not rows:
        return "No tickets match that.\nQuery was:\n" + sql
    lines = [" | ".join(columns)]
    lines += [" | ".join(str(v) for v in row) for row in rows]
    return "\n".join(lines) + "\n\nQuery was:\n" + sql


def triage_ticket(llm, text):
    """Triage: category, priority, related SOP, and a draft reply."""
    prompt = ChatPromptTemplate.from_template(TRIAGE_SYSTEM_PROMPT)
    chain = prompt | llm | StrOutputParser()
    return chain.invoke({"text": text})


def main() -> None:
    parser = argparse.ArgumentParser(description="Day 2 agent — SOP + SQL + triage (insurance version)")
    parser.add_argument("--question", help="Ask one question and exit")
    parser.add_argument("--triage", help="Triage one new ticket text and exit")
    args = parser.parse_args()

    check_key_and_db()
    llm = ChatGoogleGenerativeAI(model=MODEL_NAME, temperature=0)
    retriever = build_sop_retriever()
    print("Day 2 agent ready — SOP search, SQL on tickets, and triage.")

    if args.triage:
        print("\n[Tool: triage]")
        print(triage_ticket(llm, args.triage))
        return
    if args.question:
        tool = route_question(llm, args.question)
        print(f"\n[Tool chosen: {tool}]")
        if tool == "tickets":
            print(query_tickets(llm, args.question))
        elif tool == "triage":
            print(triage_ticket(llm, args.question))
        else:
            print(search_sops(llm, retriever, args.question))
        return
    while True:
        question = input("\nAsk a question (or type exit): ").strip()
        if question.lower() in {"exit", "quit"}:
            break
        if not question:
            continue
        tool = route_question(llm, question)
        print(f"\n[Tool chosen: {tool}]")
        if tool == "tickets":
            print(query_tickets(llm, question))
        elif tool == "triage":
            print(triage_ticket(llm, question))
        else:
            print(search_sops(llm, retriever, question))


if __name__ == "__main__":
    main()
