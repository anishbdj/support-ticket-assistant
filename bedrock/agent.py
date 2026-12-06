"""Day 3 — Agent on Bedrock: Support Ticket Intelligence Assistant.
INSURANCE version (Canada, non-life / title insurance).

Same shape as Day 2 agent.py, with two swaps only:
  - Gemini  -> Claude Sonnet 4.6 via the Bedrock Converse API
              (model au.anthropic.claude-sonnet-4-6, region ap-southeast-2)
  - FAISS   -> Bedrock Knowledge Base (Retrieve API, top 3 chunks)
              KB ID comes from bedrock/kb.json (created by create_kb.py)

Everything else is unchanged from Day 2:
  - Router: one Claude call, one word — sop / tickets / triage
  - Tool A — SOP search: Retrieve 3 chunks, extract the SOP ID from
    each chunk's text, answer only from them, cite SOP-xxx — <title>
  - Tool B — SQL on tickets.db: Claude writes ONE SELECT, our code
    checks it (SELECT only, tickets table only), then runs it
  - Triage: category, priority, related SOP, draft reply (no fix time)
  - tickets.db is the same local SQLite file as Day 2

Run from the repo root, in the .venv:
    python bedrock/agent.py --question "How many High priority Claims tickets are Open?"
    python bedrock/agent.py --question "How do I file a water damage claim on a home policy?"
    python bedrock/agent.py --triage "My home policy renewal was not generated"
    python bedrock/agent.py   # interactive
"""

import argparse
import json
import os
import re
import sqlite3
from pathlib import Path

from dotenv import load_dotenv
import boto3

REGION = "ap-southeast-2"
MODEL_ID = "au.anthropic.claude-sonnet-4-6"

HERE = Path(__file__).parent
KB_JSON = HERE / "kb.json"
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

SOP_RE = re.compile(r"SOP-(\d{3})")


def extract_source(text: str) -> str:
    """SOP ID + title out of a raw CSV-row chunk, e.g. SOP-041,Water damage..."""
    m = SOP_RE.search(text)
    if not m:
        return "sops.csv"
    sop_id = f"SOP-{m.group(1)}"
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


class Claude:
    """One small wrapper around the Bedrock Converse API, so the rest
    of the code reads like Day 2: ask(question) -> text answer."""

    def __init__(self):
        self.client = boto3.client("bedrock-runtime", region_name=REGION)

    def ask(self, system: str, user_text: str) -> str:
        reply = self.client.converse(
            modelId=MODEL_ID,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": user_text}]}],
            inferenceConfig={"temperature": 0, "maxTokens": 800},
        )
        return reply["output"]["message"]["content"][0]["text"].strip()


def check_key_and_db():
    load_dotenv()
    if not os.getenv("AWS_ACCESS_KEY_ID") or not os.getenv("AWS_SECRET_ACCESS_KEY"):
        raise SystemExit(
            "AWS credentials are missing from .env. Add AWS_ACCESS_KEY_ID, "
            "AWS_SECRET_ACCESS_KEY and AWS_REGION=ap-southeast-2, then re-run."
        )
    if not DB_PATH.exists():
        raise SystemExit(
            "tickets.db not found. Run this first, then run bedrock/agent.py again:\n"
            "    python load_tickets.py"
        )
    get_kb_id()  # stops with a plain message if the KB was never created


def route_question(claude, question):
    """Router: ask Claude for ONE word — sop, tickets, or triage."""
    answer = claude.ask(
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


def search_sops(claude, kb_id, question):
    """Tool A — SOP search via the Knowledge Base: Retrieve 3 chunks,
    extract their SOP IDs, answer only from them."""
    runtime = boto3.client("bedrock-agent-runtime", region_name=REGION)
    resp = runtime.retrieve(
        knowledgeBaseId=kb_id,
        retrievalQuery={"text": question},
        retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": 3}},
    )
    results = resp.get("retrievalResults", [])
    if not results:
        return "Not found in the SOPs — please raise a ticket."
    chunks, sources = [], []
    for r in results:
        text = r["content"]["text"]
        chunks.append(text)
        sources.append(extract_source(text))
    context = "\n\n---\n\n".join(
        f"[{s}]\n{c}" for s, c in zip(sources, chunks)
    )
    answer = claude.ask(
        SOP_SYSTEM_PROMPT,
        f"SOPs:\n{context}\n\nQuestion: {question}",
    )
    # If Claude already ended with a Source line, keep it; otherwise
    # add ours from the top retrieved chunk.
    if "Source:" not in answer:
        answer += f"\n\nSource: {sources[0]}"
    return answer


def query_tickets(claude, question):
    """Tool B — SQL: Claude writes ONE SELECT, our code checks it, then runs it."""
    sql = claude.ask(SQL_SYSTEM_PROMPT, f"Question: {question}").strip()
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


def triage_ticket(claude, text):
    """Triage: category, priority, related SOP, and a draft reply."""
    return claude.ask(TRIAGE_SYSTEM_PROMPT, f"Ticket text: {text}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Day 3 agent — KB SOP + SQL + triage on Bedrock (insurance version)")
    parser.add_argument("--question", help="Ask one question and exit")
    parser.add_argument("--triage", help="Triage one new ticket text and exit")
    args = parser.parse_args()

    check_key_and_db()
    claude = Claude()
    kb_id = get_kb_id()
    print("Day 3 agent ready — Knowledge Base SOP search, SQL on tickets, and triage (Claude Sonnet 4.6).")

    if args.triage:
        print("\n[Tool: triage]")
        print(triage_ticket(claude, args.triage))
        return
    if args.question:
        tool = route_question(claude, args.question)
        print(f"\n[Tool chosen: {tool}]")
        if tool == "tickets":
            print(query_tickets(claude, args.question))
        elif tool == "triage":
            print(triage_ticket(claude, args.question))
        else:
            print(search_sops(claude, kb_id, args.question))
        return
    while True:
        question = input("\nAsk a question (or type exit): ").strip()
        if question.lower() in {"exit", "quit"}:
            break
        if not question:
            continue
        tool = route_question(claude, question)
        print(f"\n[Tool chosen: {tool}]")
        if tool == "tickets":
            print(query_tickets(claude, question))
        elif tool == "triage":
            print(triage_ticket(claude, question))
        else:
            print(search_sops(claude, kb_id, question))


if __name__ == "__main__":
    main()
