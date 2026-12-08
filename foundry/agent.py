"""Foundry — Agent: Support Ticket Intelligence Assistant.
INSURANCE version (Canada, non-life / title insurance).

Same shape as Day 2 agent.py and Day 3 bedrock/agent.py, with two swaps only:
  - Gemini / Claude -> GPT-4.1-mini via Azure OpenAI
              (deployment name from AZURE_OPENAI_CHAT_DEPLOYMENT,
               endpoint + key from .env — see check_key_and_db() below)
  - FAISS / Bedrock KB -> Azure AI Search
              (index name from AZURE_SEARCH_INDEX, created by
               foundry/create_search_index.py — see that file)

Everything else is unchanged from Day 2:
  - Router: one GPT-4.1-mini call, one word — sop / tickets / triage
  - Tool A — SOP search: Azure AI Search, top 3 documents,
    answer only from them, cite SOP-xxx — <title>
  - Tool B — SQL on tickets.db: GPT-4.1-mini writes ONE SELECT, our code
    checks it (SELECT only, tickets table only, column is `category`
    never `type`), then runs it
  - Triage: category, priority, related SOP, draft reply (no fix time)
  - tickets.db is the same local SQLite file as Day 2, read from
    local disk at the repo root (HERE.parent / "tickets.db").
    sops.csv is NOT read by this file — it was read once by
    foundry/create_search_index.py, which uploaded it to Azure AI
    Search. This file only searches that index.

NOT RUN YET — why:
  The Azure subscription exists (Active, 2026-12-07) but the $200
  free credit was never allocated (Azure credits page: original
  amount $0.00, effective 12/8/2026, expiring 12/9/2026).
  Support request 2612080040005062 (2026-12-08) is open with
  Microsoft Billing about it. Foundry project
  'support-ticket-assistant' (East US 2) and a GPT-4.1-mini
  deployment (Global Standard, deployment name gpt-4.1-mini)
  were created 2026-12-08 on pay-as-you-go — deploying is free,
  model calls cost a few cents. Azure AI Search service / index
  is NOT created yet, so search_sops() cannot run yet. This file
  is ready to run the moment the search index exists — no Azure
  call is made by writing it.
  Note: gpt-4.1-mini was the original plan, but it is marked
  Deprecated in Foundry (retiring 13 Apr 2027), so the deployment
  uses gpt-4.1-mini instead.

Run from the repo root, in the .venv, once Azure is ready:
    python foundry/agent.py --question "How many High priority Claims tickets are Open?"
    python foundry/agent.py --question "How do I file a water damage claim on a home policy?"
    python foundry/agent.py --triage "My home policy renewal was not generated"
    python foundry/agent.py   # interactive

.env values this file needs (never committed — .env is git-ignored):
    AZURE_OPENAI_ENDPOINT=https://<your-foundry-resource>.openai.azure.com/
    AZURE_OPENAI_API_KEY=<your key — from the Foundry project, never paste in chat>
    AZURE_OPENAI_CHAT_DEPLOYMENT=gpt-4.1-mini
    AZURE_SEARCH_ENDPOINT=https://<your-search-service>.search.windows.net
    AZURE_SEARCH_API_KEY=<your search key>
    AZURE_SEARCH_INDEX=insurance-sops
"""

import argparse
import os
import re
import sqlite3
from pathlib import Path

from dotenv import load_dotenv
from openai import AzureOpenAI
from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient

# Chat model: GPT-4.1-mini deployment in the Foundry project.
# The deployment NAME is what the code calls — it is not the model
# version. Keep it as "gpt-4.1-mini" unless the deployment was
# created under a different name in the portal. It is read inside
# GPT.__init__ (after load_dotenv() runs in check_key_and_db()),
# so a value in .env is picked up.
API_VERSION = "2024-10-21"

HERE = Path(__file__).parent
DB_PATH = HERE.parent / "tickets.db"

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
"""

SQL_SYSTEM_PROMPT = """Write ONE SQLite query for the question below.
Use only this schema:
{schema}
Rules:
- SELECT only. Never INSERT, UPDATE, DELETE, DROP, or ALTER.
- Query the table `tickets` only.
- The category column is named exactly `category` — never write `type`.
  For example: WHERE category = 'Claims', never WHERE type = 'Claims'.
- Return at most 20 rows (use LIMIT 20).
- Answer with the SQL query only — no explanation, no markdown, no backticks.
"""

TRIAGE_SYSTEM_PROMPT = """You are a support ticket triage assistant for a Canadian insurance application.
Read the new ticket text below and answer in exactly this format, one line each:
Category: <one of Policy Issuance, Underwriting, Claims, Endorsements, Billing, Documents, Portal, Integration, Renewals, Cancellations>
Priority: <one of High, Medium, Low>
Related SOP: <one of SOP-001 to SOP-100 with its title, or None>
Draft reply: <one short polite reply, asking for any missing detail, never promising a fix time>
"""


class GPT:
    """One small wrapper around Azure OpenAI, so the rest of the
    code reads like Day 2 / Day 3: ask(system, user_text) -> text."""

    def __init__(self):
        self.client = AzureOpenAI(
            api_key=os.getenv("AZURE_OPENAI_API_KEY"),
            azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
            api_version=API_VERSION,
        )
        self.deployment = os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT", "gpt-4.1-mini")

    def ask(self, system: str, user_text: str) -> str:
        reply = self.client.chat.completions.create(
            model=self.deployment,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_text},
            ],
            temperature=0,
            max_tokens=800,
        )
        return reply.choices[0].message.content.strip()


def get_search_client() -> SearchClient:
    """Azure AI Search client for the SOP index.

    The index is created by foundry/create_search_index.py, which
    reads sops.csv from local disk and uploads one document per
    SOP scenario (200 documents). This file only searches it.
    """
    endpoint = os.getenv("AZURE_SEARCH_ENDPOINT")
    api_key = os.getenv("AZURE_SEARCH_API_KEY")
    index = os.getenv("AZURE_SEARCH_INDEX", "insurance-sops")
    if not endpoint or not api_key:
        raise SystemExit(
            "Azure AI Search is not configured in .env. Add "
            "AZURE_SEARCH_ENDPOINT and AZURE_SEARCH_API_KEY, then "
            "run foundry/create_search_index.py first."
        )
    return SearchClient(endpoint, index, AzureKeyCredential(api_key))


def check_key_and_db():
    """Stop early with a plain message if a key, endpoint, or tickets.db is missing."""
    load_dotenv()
    missing = []
    for name in ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY",
                 "AZURE_SEARCH_ENDPOINT", "AZURE_SEARCH_API_KEY"):
        if not os.getenv(name):
            missing.append(name)
    if missing:
        raise SystemExit(
            "Missing from .env: " + ", ".join(missing) + ". "
            "Add them from the Foundry project / Azure AI Search "
            "service in the portal (keys are never committed — "
            ".env is git-ignored), then re-run."
        )
    if not DB_PATH.exists():
        raise SystemExit(
            "tickets.db not found. Run this first, then run foundry/agent.py again:\n"
            "    python load_tickets.py"
        )


def route_question(gpt, question):
    """Router: ask GPT-4.1-mini for ONE word — sop, tickets, or triage."""
    answer = gpt.ask(
        "Decide which tool answers this support question. "
        "Answer with exactly one word, nothing else.\n"
        "- sop: the question asks HOW to do something (steps, fix, issue, process)\n"
        "- tickets: the question asks ABOUT existing tickets (how many, list, which ones)\n"
        "- triage: the question is a NEW problem being reported for the first time",
        f"Question: {question}",
    )
    word = answer.strip().lower()
    if "ticket" in word:
        return "tickets"
    if "triage" in word:
        return "triage"
    return "sop"


def search_sops(gpt, search_client, question):
    """Tool A — SOP search via Azure AI Search: top 3 documents,
    answer only from them, cite SOP-xxx — <title>."""
    results = search_client.search(
        search_text=question,
        top=3,
        select=["sop_id", "sop_title", "content"],
    )
    docs = list(results)
    if not docs:
        return "Not found in the SOPs — please raise a ticket."
    chunks, sources = [], []
    for d in docs:
        sop_id = d.get("sop_id", "")
        title = d.get("sop_title", "")
        source = f"{sop_id} — {title}" if sop_id and title else (sop_id or "sops.csv")
        sources.append(source)
        chunks.append(d.get("content", ""))
    context = "\n\n---\n\n".join(
        f"[{s}]\n{c}" for s, c in zip(sources, chunks)
    )
    answer = gpt.ask(
        SOP_SYSTEM_PROMPT,
        f"SOPs:\n{context}\n\nQuestion: {question}",
    )
    # If GPT-4.1-mini already ended with a Source line, keep it;
    # otherwise add ours from the top retrieved document.
    if "Source:" not in answer:
        answer += f"\n\nSource: {sources[0]}"
    return answer


def query_tickets(gpt, question):
    """Tool B — SQL: GPT-4.1-mini writes ONE SELECT, our code checks it, then runs it."""
    sql = gpt.ask(SQL_SYSTEM_PROMPT.format(schema=TABLE_SCHEMA), f"Question: {question}").strip()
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


def triage_ticket(gpt, text):
    """Triage: category, priority, related SOP, and a draft reply."""
    return gpt.ask(TRIAGE_SYSTEM_PROMPT, f"Ticket text: {text}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Foundry agent — Azure AI Search SOP + SQL + triage on GPT-4.1-mini (insurance version)")
    parser.add_argument("--question", help="Ask one question and exit")
    parser.add_argument("--triage", help="Triage one new ticket text and exit")
    args = parser.parse_args()

    check_key_and_db()
    gpt = GPT()
    search_client = get_search_client()
    print("Foundry agent ready — Azure AI Search SOP search, SQL on tickets, and triage (GPT-4.1-mini).")

    if args.triage:
        print("\n[Tool: triage]")
        print(triage_ticket(gpt, args.triage))
        return
    if args.question:
        tool = route_question(gpt, args.question)
        print(f"\n[Tool chosen: {tool}]")
        if tool == "tickets":
            print(query_tickets(gpt, args.question))
        elif tool == "triage":
            print(triage_ticket(gpt, args.question))
        else:
            print(search_sops(gpt, search_client, args.question))
        return
    while True:
        question = input("\nAsk a question (or type exit): ").strip()
        if question.lower() in {"exit", "quit"}:
            break
        if not question:
            continue
        tool = route_question(gpt, question)
        print(f"\n[Tool chosen: {tool}]")
        if tool == "tickets":
            print(query_tickets(gpt, question))
        elif tool == "triage":
            print(triage_ticket(gpt, question))
        else:
            print(search_sops(gpt, search_client, question))


if __name__ == "__main__":
    main()
