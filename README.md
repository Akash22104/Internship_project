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

1. Create a virtual environment and install dependencies:

   ```
   python3 -m venv .venv
   source .venv/bin/activate     # macOS/Linux
   # Windows: .venv\Scripts\activate
   python -m pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and fill in your keys:

   ```
   GROQ_API_KEY=       # required — https://console.groq.com/keys
   VOYAGE_API_KEY=     # optional — only used if USE_VOYAGE_EMBEDDINGS is True in config.py
   DJANGO_DEBUG=1      # keep enabled only for local development
   ```

   For production, set `DJANGO_DEBUG=0` and provide a long random `DJANGO_SECRET_KEY`,
   plus comma-separated `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`. The
   server intentionally refuses to start in production without a secret key.

## Production persistence and operations

Use managed PostgreSQL by setting `DATABASE_URL` to a `postgresql://...` URL. Without it,
the app uses local SQLite for development only. Mount durable storage and set `CHROMA_DIR`,
`DATA_DIR`, and `DJANGO_MEDIA_ROOT` so vector data, staff-uploaded knowledge, and face-profile
files survive container restarts. Configure Django with a shared cache such as Redis in
production; the built-in local-memory cache cannot enforce rate limits across multiple workers.

Grant operational access explicitly in Django Admin:

- `chat.manage_knowledge_base` for source upload, manual entry, review, and deletion;
- `chat.view_organization_analytics` for usage and feedback dashboards;
- `chat.manage_tickets` for support-ticket management.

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

## Login and staff access

All users sign in at http://127.0.0.1:8000/accounts/login/. Staff users use the same login page;
there is no separate staff login.

Create the first administrator locally:

```bash
python manage.py createsuperuser
```

Then use http://127.0.0.1:8000/admin/ to manage users. Grant the relevant `chat` permissions
to show **Upload document**, **Add policy/data**, and **Analytics** controls in the main
application; staff status alone is not enough.

Manual policies and data are added from **Add policy/data**. They are stored under
`data/<domain>/uploads/`, indexed immediately, and become searchable without rebuilding all
vector stores.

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
- Knowledge-base upload, deletion, and organization-wide analytics require explicit Django
  permissions. Uploaded documents are size/signature-checked before extraction and indexing.
- `agents/orchestrator.py` — LangGraph supervisor: condenses follow-ups, classifies intent,
  routes to one or more specialist agents, merges their answers
- `agents/rag_base.py` — shared retrieval + prompting logic used by the four document-backed
  agents (`hr_policy_agent.py`, `it_helpdesk_agent.py`, `tech_docs_agent.py`,
  `project_knowledge_agent.py`)
- `agents/people_asset_agent.py` — expert-finder / asset tracker; passes the small structured
  `data/people_assets/*.json` directly to the LLM instead of using RAG
- `agents/general_assistant_agent.py` — fallback agent: answers general questions and clearly
  labels them `General information — not company policy`
- Specialist agents answer company-specific questions from retrieved company context with source
  citations; when retrieval finds no relevant context, they offer clearly labeled general guidance
  without presenting it as company policy
- `ingestion/` — document loaders + Chroma vector store builder
- `data/` — mock source documents per domain
- `tests/eval_questions.py` — manual spot-check: runs representative questions through the
  orchestrator and prints routing + answers for visual review (`python -m tests.eval_questions`)
