# Day 1 — Local RAG prototype (free, no cloud bill)

**Goal for today:** ask a question, get an answer with a citation — from your own SOPs, not from the model's memory. About 3–4 hours.

## What is ready in this folder

- `sops/` — 5 synthetic SOPs (made up, no real Infosys data):
  SOP-01 password reset / lockout, SOP-02 VPN, SOP-03 printer,
  SOP-04 Outlook not syncing, SOP-05 laptop slow / disk full.
- `tickets.csv` — 10 synthetic tickets, one per SOP theme, with
  ticket_id, title, category, priority, status, description, related_sop.
- `load_tickets.py` — builds `tickets.db` (SQLite) from the CSV. Day 2's SQL tool uses it. Run `python load_tickets.py` once; no key needed.
- `app_day1.py` — the RAG chatbot (LangChain + Gemini). Answers only from the SOPs and names the SOP file as the source. If no SOP covers the question it says "Not found in the SOPs — please raise a ticket."
- `requirements.txt` — LangChain, Gemini, FAISS (local vector search), dotenv.

## Two things to confirm before starting (reply in the Bedrock chat)

1. **Gemini key:** did you save it somewhere safe after deleting the old Codespace "ubiquitous memory"? This is still unconfirmed since 27 Nov. If it is lost, a new free key from Google AI Studio takes 5 minutes — no card.
2. **AWS account:** do you already have one? Only needed for Day 3 (Bedrock). If not, we create the account request on Day 1 so Day 3 is not blocked. Nothing to pay yet — Day 1 and Day 2 are free/local.

## Steps (one at a time, in the Codespace)

1. Create a fresh Codespace from your repo `anishbdj/Learning-AI-Python`.
2. Copy this `day1` folder into the repo (or paste the files in).
3. `pip install -r requirements.txt`
4. Create `.env` in the day1 folder with one line: `GOOGLE_API_KEY=your-key-here` (never commit `.env` — it is git-ignored).
5. `python load_tickets.py` — check it prints "Created tickets.db with 10 tickets."
6. `python app_day1.py --question "How do I reset my password?"`

## Test it with these 4 questions

| Ask | Should answer from |
|---|---|
| How do I reset my password? | SOP-01 |
| My VPN keeps disconnecting from home | SOP-02 |
| Outlook is not receiving new emails | SOP-04 |
| How do I book a meeting room? | Nothing — should say "Not found in the SOPs" |

If the 4th question gets an invented answer, the guardrail prompt needs fixing — that is the Day 2 lesson, not a failure of Day 1.

## High-level concepts (5 minutes each, what / why only)

- **LLM** = the brain that writes the answer.
- **Embedding** = turning text into numbers for meaning.
- **Vector search** = finding the most similar SOP.
- **RAG** = answer from your docs, not from memory.
- **Chunking** = cutting long docs into small pieces so search works.

## What "done" looks like tonight

- The 4 test questions behave as above, and you can say honestly:
  "Built an MVP RAG support assistant on Gemini" — not exam-ready, not production-ready. That is the point of the 3-day order: see it work first, theory after.
- Day 2 (tomorrow): add the agent — SOP-search tool + SQL tool on `tickets.db` + triage. Day 3: same code on Bedrock.
