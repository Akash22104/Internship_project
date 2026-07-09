---
title: Multi-Agent RAG Employee Assistant
emoji: 🤖
colorFrom: indigo
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
---

# Multi-Agent RAG Employee Assistant

A Django chat app that routes employee questions to specialist agents (HR policy, IT
helpdesk, tech docs, project knowledge, or people/asset lookup) using a LangGraph
supervisor, then answers with cited sources.

## Setup

1. Create a virtualenv and install dependencies:

   ```
   python -m venv venv
   venv\Scripts\activate        # Windows
   pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and fill in your keys:

   ```
   GROQ_API_KEY=       # required — https://console.groq.com/keys
   VOYAGE_API_KEY=     # optional — only used if USE_VOYAGE_EMBEDDINGS is True in config.py
   ```

3. Build the vector stores (reads `data/*` into Chroma):

   ```
   python -m ingestion.build_vectorstores
   ```

4. Apply Django migrations (creates the local sqlite db used for session-backed chat history):

   ```
   python manage.py migrate
   ```

5. Run the app:

   ```
   python manage.py runserver
   ```

   Then open http://127.0.0.1:8000/.

## Embeddings: local vs. Voyage AI

By default (`USE_VOYAGE_EMBEDDINGS = False` in `config.py`) embeddings run locally via
`sentence-transformers/all-MiniLM-L6-v2` — no external API, no rate limits.

Voyage AI's free tier is capped at 3 requests/minute without a payment method, which is too
slow for interactive chat. To switch to Voyage: add billing to your Voyage account, set
`USE_VOYAGE_EMBEDDINGS = True`, then **rebuild the vector stores** (step 3 above) — Chroma
collections are pinned to whichever embedding model created them, so local (384-dim) and
Voyage (1024-dim) vectors aren't interchangeable in the same store.

## Project layout

- `webapp/` — Django project (settings, root urls)
- `chat/` — Django app: `views.py` renders the chat page and exposes the `/ask/` JSON
  endpoint; conversation history is kept in the Django session (`request.session`)
- `chat/templates/chat/index.html`, `chat/static/chat/` — chat UI (fetch-based, no page
  reloads) and its CSS/JS
- `agents/orchestrator.py` — LangGraph supervisor: condenses follow-ups, classifies intent,
  routes to one or more specialist agents, merges their answers
- `agents/rag_base.py` — shared retrieval + prompting logic used by the four document-backed
  agents (`hr_policy_agent.py`, `it_helpdesk_agent.py`, `tech_docs_agent.py`,
  `project_knowledge_agent.py`)
- `agents/people_asset_agent.py` — expert-finder / asset tracker; passes the small structured
  `data/people_assets/*.json` directly to the LLM instead of using RAG
- `agents/general_assistant_agent.py` — fallback agent: answers general questions from LLM
  knowledge when no specialist domain matches, so the assistant never refuses a question.
  Specialists likewise fall back to clearly-marked general knowledge when the documents
  don't cover an answer
- `ingestion/` — document loaders + Chroma vector store builder
- `data/` — mock source documents per domain
- `tests/eval_questions.py` — manual spot-check: runs representative questions through the
  orchestrator and prints routing + answers for visual review (`python -m tests.eval_questions`)
