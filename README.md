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
files survive container restarts. Set `REDIS_URL` (for example `redis://localhost:6379/0`) so rate
limits are shared across workers and instances. Without it, production falls back to a database
cache table created by `python manage.py createcachetable`, which the Docker entrypoint runs.
Local development uses an in-memory cache.

Several processes may share `CHROMA_DIR`. Every upload, deletion, or rebuild writes a new
`kb_version` stamp beside the domain's vector store. Each process checks the stamp before searching
and reloads its indexes and cached answers when it changes, so all workers see the same documents.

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
there is no separate staff login. The **Face ID** tab signs in with the face alone: the camera
capture is compared with every enrolled face, and the closest account is signed in only when it is
within the match threshold and clearly closer than any other account. New users enroll at signup;
existing users enroll from the ☺ button in the sidebar (`/accounts/face-setup/`). One face can be
enrolled on only one account. There is no liveness check, so a good photo of an enrolled person can
pass; keep password sign-in for sensitive deployments. The first Face ID request downloads the
Facenet512 weights (~95 MB) into `~/.deepface/weights`.

Create the first administrator locally:

```bash
python manage.py createsuperuser
```

Then use http://127.0.0.1:8000/admin/ to manage users. Grant the relevant `chat` permissions
to show **Upload document**, **Add policy/data**, and **Analytics** controls in the main
application; staff status alone is not enough.

Manual policies and data are added from **Add policy/data**. They are stored in the ingestion queue,
then copied under `data/<domain>/uploads/` and indexed by the worker without rebuilding all vector
stores.

## Support automation and model quality

- Confirmed IT tickets receive an AI triage category, recommended priority, and a confidence/reason
  record. Ticket creation remains explicitly confirmed by the employee. A documented fix is only
  suggested when the IT knowledge agent retrieved a supporting source; keyword triage remains as a
  fallback if the model provider is unavailable.
- Knowledge uploads are durably queued in Django and processed by a separate worker. Run
  `python manage.py process_knowledge_jobs` alongside the web server. Add `--once` for a one-shot
  worker; queued, processing, completed, and failed jobs are visible in Django Admin. Persist
  `MEDIA_ROOT` in deployments because queued source files are held there until processed. The
  Docker entrypoint supervises the worker and web server together. `manage.py runserver` runs the
  worker in a background thread for local development; set `KNOWLEDGE_WORKER_IN_PROCESS=0` to run
  the worker command separately instead.
- Negative answer feedback enters a review queue in Django Admin. Reviewers assign an issue category
  and a de-identified reference note, then approve selected reviewed examples for export with
  `python manage.py export_feedback_eval`. Exported examples are for human-curated evaluation, not
  automatic model training.
- Staff with `chat.manage_tickets` can propose only ticket priority or status changes. A different
  staff member must approve or reject the proposal; approved changes are applied and audited. This
  allowlist is intentionally limited to changes supported by the app. If triage recommends a
  different priority than the employee selected, it creates a pending approval for support staff.
- In Django Admin, filter **Messages** by pending feedback, assign a review category and a
  de-identified reference note, then approve curated examples for export. The **Support actions**
  list exposes pending priority/status proposals for independent review.
- `python -m tests.evaluation` runs the 101 labelled questions in `tests/golden_set.py` and measures
  routing (with a confusion matrix), source recall/MRR against labelled source files, key-fact
  accuracy, abstention on questions no document answers, citations, LLM-judged faithfulness,
  latency, and token usage. Each result gets a failure type for error analysis. Add `--baseline`
  to compare against answers without retrieval. Optional thresholds fail the command when a
  metric regresses.
- `python -m tests.ablation` compares retrievers (vector, BM25, hybrid, with and without the
  reranker), context expansion, and relevance-gate thresholds on the same labels. It runs locally
  with no model-provider calls.
- `python -m tests.judge_agreement export` writes a blind labelling sheet from the latest
  evaluation; after filling in human labels, `score` reports agreement and Cohen's kappa with the
  LLM judge.
  A manual GitHub Actions workflow runs the paid model-backed evaluation when repository variable
  `ENABLE_RAG_EVAL=true` and secret `GROQ_API_KEY` are configured. Django CI checks migrations and
  runs application tests on Python 3.11 and 3.12, matching local development and the Docker image.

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
- `ingestion/` — document loaders + Chroma vector store builder. Rebuilds include staff uploads
  from `data/<domain>/uploads/`.
- `data/` — mock source documents per domain
- `tests/eval_questions.py` — manual spot-check: runs representative questions through the
  orchestrator and prints routing + answers for visual review (`python -m tests.eval_questions`)
