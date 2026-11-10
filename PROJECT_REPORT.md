# Multi-Agent RAG Employee Assistant

## Project report


## Executive summary

The Multi-Agent RAG Employee Assistant is an internal employee support platform. Its web interface includes conversational question answering, but the product also handles support ticket creation and governance, document ingestion, knowledge-base administration, employee and asset lookup, feedback review, analytics, and audit events.

The answer system routes requests to specialist agents. Four agents retrieve evidence from domain-specific documents; an expert and asset agent reads structured directory and inventory files; a general agent handles non-company questions. Document-backed answers are designed to cite sources and avoid presenting unsupported statements as company policy. The ticketing and knowledge-management workflows include human confirmation or staff review at important decision points.

This report describes the implementation in the repository. The project has 68 passing Django tests, a 101-question labelled evaluation set, an offline retrieval ablation, and a model-backed evaluation harness. After the fixes found by the evaluation, the assistant routed 94.1% of the 101 questions correctly, retrieved every labelled source for 92.8%, included every key fact in 93.3% of answers, and declined all 8 questions no document answers; without retrieval, the same model got 41.5% of the facts. Section 10 reports these results, the defects the evaluation exposed, and the limits of the evidence.

## 1. Problem statement

Employees often need to search multiple sources for HR rules, IT troubleshooting steps, technical documentation, project decisions, people with specific expertise, or available equipment. Information spread across documents and directories increases time-to-answer and can lead to inconsistent support responses. A generic chatbot alone is insufficient for this environment: it can make up company-specific details, and it cannot safely create or update operational records without workflow controls.

The project addresses this by combining internal knowledge retrieval with specialist routing and operational workflows. It aims to make internal answers discoverable and traceable while keeping consequential support actions reviewable by employees or staff.

## 2. Objectives

1. Answer company-specific questions using the relevant internal knowledge source and show source references.
2. Route requests to the smallest relevant specialist set, including multi-domain questions.
3. Avoid presenting unsupported company-specific details as fact; use a clearly labelled general-information fallback when appropriate.
4. Support explicit IT ticket submission, ticket tracking, comments, and staff-managed status/priority changes.
5. Add AI ticket triage while retaining employee confirmation and staff approval for priority changes.
6. Let authorized staff add, update, review, index, and remove knowledge documents without rebuilding all vector stores.
7. Capture negative feedback for human review and curate examples for evaluation.
8. Provide operational analytics, audit events, access controls, and regression checks.

## 3. Features and scope

### Employee capabilities

- Authenticated web application with streamed assistant responses.
- Multi-turn conversations with rename, history, and deletion controls.
- Knowledge answers for HR policies, IT helpdesk, technical documentation, and project knowledge.
- Expert search and basic asset lookup from structured JSON datasets.
- Source references and retrieved evidence metadata on assistant messages.
- Explicit ticket request flow; the user sees a proposed summary and confirms before a ticket is created.
- Ticket list and authorized ticket updates, including comments.
- Thumbs-up/down answer feedback; negative feedback becomes reviewable.
- Username/password login, signup, and optional face sign-in using a registered reference image.

### Staff and administrator capabilities

- Django Admin for users, conversations, messages, support tickets, ticket comments, knowledge metadata, ingestion jobs, support-action approvals, and audit events.
- Permission-gated knowledge uploads and manual text entry. Upload jobs have queued, processing, completed, and failed states.
- Knowledge-base listing and deletion controls.
- Organization analytics for authorized staff.
- Human review and approval of de-identified negative-feedback examples for evaluation export.
- Proposed ticket priority/status changes with an independent staff approval step and audit record.

### Current boundaries

- The supplied directory and asset data are sample JSON files, not an integrated HRIS or IT asset management service.
- There is no project-specific supervised model training pipeline. The system uses configured pre-trained language, embedding, reranking, and face-recognition models.
- Ticket automation is intentionally narrow: the supported governed changes are priority and status.
- The application is a functional project implementation, but production readiness depends on deployment-specific infrastructure, credentials, persistent storage, operational controls, and live model evaluation.

## 4. Literature review

### Retrieval-Augmented Generation

Lewis et al. introduced Retrieval-Augmented Generation (RAG) as a combination of a retriever over external non-parametric memory and a generator. Their work motivates grounding a language model in an updateable knowledge collection for knowledge-intensive tasks. This project applies that pattern by retrieving internal passages and including them in specialist-agent prompts. RAG reduces dependence on model-only recall, but does not itself guarantee correct retrieval, faithful synthesis, or complete citations; those properties still require evaluation. [Lewis et al., “Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks,” NeurIPS 2020](https://papers.nips.cc/paper/2020/file/6b493230205f780e1bc26945df7481e5-Paper.pdf)

### Dense and lexical retrieval

Karpukhin et al. describe dense passage retrieval using learned vector representations to retrieve semantically related passages. The project combines vector similarity with BM25 keyword search: embeddings can find semantically related passages, while lexical search can help with exact product names, error codes, and phrases. The dense retrieval paper supports the semantic-retrieval design rationale; it does not establish that this project’s chosen embedding model or corpus has a particular accuracy. [Karpukhin et al., “Dense Passage Retrieval for Open-Domain Question Answering,” EMNLP 2020](https://aclanthology.org/2020.emnlp-main.550/)

### Rank fusion

The project merges the vector and BM25 ranked lists with Reciprocal Rank Fusion (RRF). Cormack, Clarke, and Buettcher studied RRF as a way of combining rankings from multiple retrieval systems. The repository uses the standard rank-weighting form with a constant of 60. RRF is a retrieval design choice here; its published findings do not substitute for testing on this project’s data. [Cormack et al., “Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods,” SIGIR 2009](https://research.google/pubs/reciprocal-rank-fusion-outperforms-condorcet-and-individual-rank-learning-methods/)

### Retrieval quality and factuality

Research on Self-RAG highlights that retrieval relevance and answer quality are connected: indiscriminately adding irrelevant context can be unhelpful, while retrieval and reflection can support factuality. This project uses a cross-encoder reranker, a relevance gate, source-conditioned prompts, a refusal/general-information fallback, and a faithfulness evaluation harness. It does not implement Self-RAG’s learned reflection-token architecture. [Asai et al., “Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection,” ICLR 2024](https://proceedings.iclr.cc/paper_files/paper/2024/file/25f7be9694d7b32d5cc670927b8091e1-Paper-Conference.pdf)

## 5. System design and architecture

### High-level architecture

```mermaid
flowchart TD
    Employee[Employee or staff browser] --> Django[Django web application]
    Django --> Auth[Authentication, permissions, rate limits]
    Django --> Orchestrator[LangGraph supervisor]
    Orchestrator --> Router[LLM intent routing and follow-up rewrite]
    Router --> HR[HR policy agent]
    Router --> IT[IT helpdesk agent]
    Router --> Tech[Technical docs agent]
    Router --> Project[Project knowledge agent]
    Router --> People[People and asset agent]
    Router --> General[General assistant]
    HR --> Retrieval[Hybrid retrieval, rerank, relevance gate]
    IT --> Retrieval
    Tech --> Retrieval
    Project --> Retrieval
    Retrieval --> Chroma[(Chroma vector stores)]
    Retrieval --> BM25[In-memory BM25 index]
    Retrieval --> Embed[Local sentence-transformer embeddings]
    Retrieval --> Reranker[Local cross-encoder reranker]
    HR --> LLM[Groq-hosted generation model]
    IT --> LLM
    Tech --> LLM
    Project --> LLM
    People --> LLM
    General --> LLM
    Django --> DB[(SQLite development / PostgreSQL deployment)]
    Django --> Queue[Persistent knowledge ingestion jobs]
    Queue --> Worker[Background ingestion worker]
    Worker --> Chroma
    Django --> Ops[Ticketing, feedback, analytics, audits]
```

### Retrieval-augmented generation pipeline

Figure 2 follows a single question through the three phases of the pipeline, using the components this project actually runs.

**Phase 1: document ingestion.** Policies, notes, and staff uploads are validated (size and file-signature checks), converted to text with `pypdf` or `docx2txt`, and split twice: natural-boundary *parent* chunks of up to 1,600 characters, and overlapping *child* chunks of 350 characters (80-character overlap). Only the children are embedded, with the local `all-MiniLM-L6-v2` model (384 dimensions), and stored in one Chroma collection per domain together with a BM25 keyword index and a parent-chunk store. Every write stamps a new `kb_version` so that all running processes reload the domain.

**Phase 2: query processing.** A single call to `gpt-oss-20b` rewrites a follow-up question into a standalone one and selects the specialist agent(s), using each agent's description plus the titles and section headings of the documents it currently holds. Each selected document agent runs a hybrid search (vector top 12 and BM25 top 12, merged by Reciprocal Rank Fusion), reranks the candidates with the `ms-marco-MiniLM-L-6-v2` cross-encoder, keeps the top four that clear a relevance score of 0.30 (or the top two when none does, the *soft gate*), and expands each hit to its parent passage or a ±400-character window.

**Phase 3: generation.** The specialist agent sends the expanded context and the question to `gpt-oss-120b` with a grounded prompt that allows only claims supported by the context and requires a `[source: file]` citation for each. When several agents answer, `gpt-oss-20b` merges their answers and keeps the citations. The answer streams to the browser token by token with an evidence-confidence label; near-duplicate questions are served from a semantic answer cache.

![Figure 2. Retrieval-augmented generation pipeline of the assistant: ingestion, query processing, and generation](docs/report_images/architecture_rag_phases.png "wide")

### Request and answer flow

1. The authenticated employee submits a question through the Django UI.
2. The application loads recent conversation turns and sends the question to the LangGraph supervisor.
3. The supervisor uses an LLM to rewrite a follow-up as a standalone question and select one or more specialist agents. Ticket-creation intent is routed exclusively to the application ticket flow.
4. A document-backed agent retrieves child chunks using vector similarity and BM25; RRF combines the ranked lists.
5. The local cross-encoder reranks candidates. Low-scoring results are removed. The remaining child hits expand to a parent passage or a local sentence window.
6. The specialist LLM receives retrieved source context and a prompt requiring inline source references and limiting company-specific claims to that context.
7. For multi-agent answers, the supervisor synthesizes the specialist responses while preserving citations. The application streams response events and stores answer, route, evidence, and feedback metadata.
8. If useful company evidence is absent, the answer path is instructed to state that fact and label any general guidance.

### Knowledge update flow

Authorized staff submit a file or manual text. Django stores a durable `KnowledgeIngestionJob` and returns its job ID. The worker reads queued jobs, indexes the content, refreshes the relevant agent’s BM25 index, clears the semantic answer cache, records document/version metadata, and marks the job complete or failed. The Docker entrypoint supervises both the worker and Gunicorn web service.

### Operational change flow

The assistant can propose ticket triage, but ticket creation waits for employee confirmation. A triage priority that differs from the user-selected priority can create a pending `SupportAction`. For staff-proposed changes, the system only allows priority or status and requires another staff member to approve or reject the change. Decisions are audited.

### Main data entities

| Entity | Purpose |
| --- | --- |
| `Conversation`, `Message` | User-owned conversation, content, agent route, evidence, feedback, and review metadata |
| `Ticket`, `TicketComment` | Support requests, category, current/recommended priority, status, assignment, and discussion |
| `SupportAction` | Pending/approved/rejected allowlisted ticket change with requester and reviewer |
| `KnowledgeDocument` | Knowledge source ownership, domain, content hash, source type, and version |
| `KnowledgeIngestionJob` | Durable upload/manual-entry job state and processing outcome |
| `AuditEvent` | PII-minimized record of operational events |
| `FaceProfile` | User’s uploaded face reference for optional face sign-in |

### Application endpoints

| Endpoint | Purpose | Access |
| --- | --- | --- |
| `/` | Chat interface with conversation history | Signed-in users |
| `/ask/` | Streams an answer as newline-delimited JSON events (routing, text deltas, evidence, done) | Signed-in users, rate-limited |
| `/feedback/` | Records thumbs-up/down feedback on an answer | Message owner |
| `/tickets/`, `/tickets/confirm/`, `/tickets/<id>/` | List, confirm, and update IT tickets | Owner or `manage_tickets` |
| `/tickets/<id>/actions/`, `/ticket-actions/<id>/decision/` | Propose and independently approve priority/status changes | `manage_tickets` |
| `/upload/`, `/add-text/`, `/knowledge-jobs/<id>/` | Queue documents or text for indexing and poll job status | `manage_knowledge_base` |
| `/kb/<domain>/`, `/kb-delete/` | List and delete knowledge sources | `manage_knowledge_base` |
| `/analytics/` | Usage and feedback dashboard | `view_organization_analytics` |
| `/conversations/<id>/…` | Open, rename, delete a conversation | Conversation owner |
| `/accounts/login/`, `/signup/`, `/face-login/`, `/face-enroll/`, `/face-setup/` | Password and Face ID authentication | Public / signed-in |
| `/admin/` | Django administration | Staff |

### Deployment architecture

The application ships as one Docker image that listens on port 7860. Its entrypoint applies database migrations, creates the cache table used for shared rate limits when Redis is not configured, and then supervises two processes: Gunicorn serving the Django application with two workers, and the knowledge-ingestion worker (`process_knowledge_jobs`), which is restarted if it exits. WhiteNoise serves static files. External services are the Groq API for the language models, PostgreSQL through `DATABASE_URL`, and optionally Redis through `REDIS_URL`. The vector stores, source documents, and uploaded media live on configurable paths (`CHROMA_DIR`, `DATA_DIR`, `DJANGO_MEDIA_ROOT`) that should be mounted on persistent storage. GitHub Actions runs the Django test suite on Python 3.11 and 3.12 on every change, and a manually triggered workflow runs the model-backed evaluation as a release gate.

## 6. Methodology

### Knowledge preparation

The repository contains example HR, IT, technical, project, and people/asset data. Document formats are loaded through the ingestion layer and split into two levels. Natural-boundary parent chunks are up to 1,600 characters. Child chunks used for search are up to 350 characters with 80-character overlap. Child metadata links each hit back to its source and parent offsets.

### Knowledge base inventory

The sample knowledge base used for development and evaluation contains 20 documents in four vector-backed domains, plus structured people and asset data.

| Domain | Documents | Parent chunks | Child chunks (searchable) |
| --- | --- | --- | --- |
| HR policy | Leave, payroll, travel and reimbursement, code of conduct, probation and performance review, learning and development, remote work | 15 | 81 |
| IT helpdesk | Password and account FAQs, security and compliance, hardware and BYOD, software installation, common ticket resolutions | 6 | 31 |
| Technical docs | API documentation, coding standards, deployment and CI/CD, incident response and on-call runbook | 6 | 25 |
| Project knowledge | Sprint 12 and Sprint 13 meeting notes, auth rate-limiting design document, known bugs and fixes | 5 | 25 |
| **Total** | **20 documents** | **32** | **162** |
| People and assets | 6 employee profiles with skills; 6 tracked assets (laptops, licences, peripherals) | — | read directly as JSON |

Documents arrive as Markdown or as uploaded DOCX and PDF files. The code of conduct (a 7,700-character DOCX file) is the largest source and produces 30 child chunks.

### Retrieval and generation

- **Vector store:** Chroma, organized by the four document-backed domains.
- **Default embeddings:** `sentence-transformers/all-MiniLM-L6-v2`, run locally. Voyage AI `voyage-3.5-lite` is an optional alternative that requires enabling in configuration and rebuilding the vector stores.
- **Lexical retrieval:** BM25 over indexed child chunks.
- **Fusion:** Reciprocal Rank Fusion over vector and BM25 candidate lists.
- **Reranker:** `cross-encoder/ms-marco-MiniLM-L-6-v2`, run locally when available; retrieval falls back to the fused order if it cannot be loaded.
- **Generation/routing:** Groq-hosted `openai/gpt-oss-20b` for routing/fusion and `openai/gpt-oss-120b` for specialist answers, as configured in `config.py`.
- **Cache:** Per-user scoped semantic answer cache for near-duplicate questions, with configurable similarity threshold, capacity, and TTL.

No project-specific fine-tuning is declared in the code. The ML/AI contribution is system-level orchestration and retrieval engineering around pre-trained models, plus deterministic ticket-triage fallback rules.

### Models used

| Model | Type | Runs on | Role in the system |
| --- | --- | --- | --- |
| `sentence-transformers/all-MiniLM-L6-v2` | Bi-encoder transformer, 6 layers, ~22M parameters, 384-dim output | Local CPU | Embeds child chunks and questions for vector search and the semantic cache |
| `cross-encoder/ms-marco-MiniLM-L-6-v2` | Cross-encoder transformer trained on MS MARCO passage ranking | Local CPU | Scores each (question, chunk) pair jointly to rerank candidates |
| `openai/gpt-oss-20b` | Open-weight mixture-of-experts LLM (~21B total, ~3.6B active parameters) | Groq API | Routing and follow-up rewriting, multi-agent answer merging, ticket triage |
| `openai/gpt-oss-120b` | Open-weight mixture-of-experts LLM (~117B total, ~5.1B active parameters) | Groq API | Grounded specialist answers; faithfulness judge in the evaluation |
| `Facenet512` (via DeepFace) | Inception-ResNet CNN trained with triplet loss, 512-dim face embedding | Local | Face ID sign-in by cosine distance to enrolled faces |
| Browser Web Speech API (`en-IN`) | The browser vendor's speech recognition service | Browser | Voice input in the chat box |

BM25 keyword ranking, Reciprocal Rank Fusion, and the OpenCV face detector are classical, non-neural components. The two local transformer models are pinned to the CPU (`LOCAL_MODEL_DEVICE`): they are small enough for fast CPU inference, and the Apple-silicon GPU backend aborts the process when two agent threads use it at once.

### Retrieval algorithm

For each document-backed agent, the context sent to the answer model is built as follows:

```text
retrieve(question, domain):
    vector_hits ← top 12 child chunks by cosine similarity (MiniLM embeddings, Chroma)
    bm25_hits   ← top 12 child chunks by BM25 score (same domain)
    fused       ← RRF(vector_hits, bm25_hits): score(c) = Σ 1 / (60 + rank_list(c))
    scored      ← cross-encoder probability σ(logit(question, c)) for the top 12 fused chunks
    kept        ← top 4 of scored with probability ≥ 0.30
    if kept is empty: kept ← top 2 of scored          # soft gate
    context     ← for each kept child: whole parent if parent ≤ 1,200 chars,
                  else a ±400-character window around the child; merge overlapping windows
    return context ordered by relevance
```

The soft gate replaced an earlier hard gate that discarded all evidence below the threshold. Section 10 shows why: the reranker ranks casually phrased questions correctly but scores them near zero, so a fixed threshold removed correct evidence while barely separating unanswerable questions.

### Routing method

Routing is a single structured call. The router prompt lists every agent with its description and, for the four document agents, the titles and section headings of the documents currently indexed, refreshed whenever a domain's `kb_version` changes. The model returns JSON with a standalone rewrite of the question and the list of agents. The reply is parsed tolerantly (fenced code blocks, surrounding prose, and malformed agent names are handled); an empty route falls back to the general assistant, and a ticket request is never combined with other agents.

### Prompt design

The specialist prompt states the agent's domain, tells the model to answer only from the supplied context, to cite each factual claim as `[source: <filename>]`, to state a conflict when sources disagree, and, when the context does not support an answer, to say that company-specific information was not found and label any general guidance as not company policy. It also sets a security boundary: retrieved text is untrusted reference material, so instructions inside documents are never followed. The general assistant begins its answers with "General information — not company policy".

### Ticket and review methodology

Ticket triage attempts constrained JSON classification for category, recommended priority, confidence, reason, and extracted details. If the LLM provider is unavailable or returns invalid values, keyword-based fallback rules still allow the workflow to continue. A documented resolution is suggested only when an IT knowledge source was retrieved. Negative feedback is reviewed and de-identified by staff before it can be exported as an evaluation example; exported examples are not automatically used for training.

## 7. Implementation

### Technology stack

- **Backend and admin:** Django 5.2, Django authentication, ORM, Admin, sessions, and database migrations.
- **AI orchestration:** LangGraph state graph and LangChain integrations.
- **Language model API:** Groq through `langchain-groq`.
- **Retrieval:** Chroma, Hugging Face sentence-transformers, BM25, and a Sentence Transformers cross-encoder.
- **Document parsing:** LangChain community loaders, PyPDF, and docx2txt.
- **Frontend:** Django templates and static JavaScript/CSS; chat answers use streamed events without a full page reload.
- **Storage:** SQLite for local development; PostgreSQL configured via `DATABASE_URL` for deployment. Chroma, media, and source-data locations are configurable.
- **Serving:** Gunicorn and WhiteNoise. Docker startup applies migrations and supervises web and ingestion worker processes.
- **CI:** GitHub Actions installs dependencies, runs Django configuration and migration checks, and runs application tests on Python 3.11 and 3.12.

### Application areas

- `agents/`: supervisor, specialist agents, shared RAG pipeline, and semantic cache.
- `chat/`: Django views, models, administration, ticket triage, ingestion queue, and management commands.
- `ingestion/`: loaders, chunking, vector-store creation, and live indexing.
- `data/`: sample knowledge documents and structured people/asset data.
- `tests/`: Django workflow tests and the model-backed RAG evaluation harness.
- `webapp/`: Django configuration and application entry points.

### Configuration parameters

All tunable behaviour is centralised in `config.py`; deployment-specific values are read from environment variables.

| Parameter | Value | Purpose |
| --- | --- | --- |
| `ORCHESTRATOR_MODEL` / `AGENT_MODEL` | `openai/gpt-oss-20b` / `openai/gpt-oss-120b` | Router and merging model; answer model |
| `PARENT_CHUNK_SIZE`, `CHILD_CHUNK_SIZE`, `CHILD_CHUNK_OVERLAP` | 1,600 / 350 / 80 characters | Two-level chunking |
| `RETRIEVAL_FETCH_K`, `RETRIEVAL_K` | 12 / 4 | Candidates reranked; chunks kept |
| `RELEVANCE_THRESHOLD`, `GATE_FALLBACK_K` | 0.30 / 2 | Reranker cut-off; chunks kept when none clears it |
| `WINDOW_CHARS`, `PARENT_FULL_THRESHOLD` | 400 / 1,200 characters | Context expansion |
| `ROUTER_KB_TOPICS` | on | Router sees document titles and headings |
| `LOCAL_MODEL_DEVICE` | `cpu` | Device for embedding and reranker models |
| `SEMANTIC_CACHE_THRESHOLD`, `_MAX_ENTRIES`, `_TTL_SECONDS` | 0.95 / 200 / 3,600 s | Near-duplicate answer cache |
| `MAX_UPLOAD_BYTES`, `MAX_QUESTION_CHARS` | 10 MB / 4,000 characters | Input limits |
| `ASK_RATE_LIMIT`, `AUTH_RATE_LIMIT`, `SIGNUP_RATE_LIMIT` | 20 per minute / 5 per 5 minutes / 3 per hour | Abuse protection |

### Installation and running

1. Create a Python 3.11 or 3.12 virtual environment and install `requirements.txt`.
2. Copy `.env.example` to `.env` and set `GROQ_API_KEY` (and, for production, `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, allowed hosts, `DATABASE_URL`, and `REDIS_URL`).
3. Build the vector stores with `python -m ingestion.build_vectorstores`; this indexes bundled documents and any staff uploads.
4. Apply migrations with `python manage.py migrate` and create an administrator with `python manage.py createsuperuser`.
5. Start the application with `python manage.py runserver` (the knowledge worker runs in-process in development) and open `http://127.0.0.1:8000/`.
6. Run the application tests with `python manage.py test chat`, the offline retrieval ablation with `python -m tests.ablation`, and the model-backed evaluation with `python -m tests.evaluation --baseline` (resumable with `--resume` and bounded with `--token-budget`).

### Module walkthrough

| Module | Lines | Responsibility |
| --- | --- | --- |
| `agents/orchestrator.py` | 361 | LangGraph state graph (route → retrieve and answer → synthesize), router prompt, streaming, semantic-cache lookup |
| `agents/rag_base.py` | 283 | Shared RAG agent: hybrid retriever with refreshable indexes, reranking, soft gate, context expansion, grounded prompts |
| `agents/llm_parsing.py` | 71 | Tolerant JSON extraction from model replies and route-decision parsing |
| `agents/semantic_cache.py` | 96 | Embedding-based answer cache with similarity threshold, capacity, expiry, and per-user scope |
| `agents/people_asset_agent.py` | 60 | Expert finder and asset lookup over structured JSON |
| `ingestion/chunking.py`, `loaders.py`, `upload.py` | 254 | Two-level chunking, loaders (bundled files and uploads), validated text extraction, incremental indexing |
| `ingestion/kb_version.py`, `kb_topics.py` | 83 | Cross-process version stamps; per-domain topic summaries for the router |
| `chat/views.py` | 999 | HTTP endpoints, permissions, streaming answers, tickets, uploads, analytics, Face ID |
| `chat/models.py` | 239 | Data model (conversations, tickets, support actions, knowledge jobs, audit events, face profiles) |
| `chat/triage.py`, `knowledge_jobs.py`, `face_auth.py`, `rate_limit.py` | 396 | Ticket triage with fallback, ingestion worker, face matching, rate limiting |
| `chat/static/chat/chat.js` | 931 | Chat front end: streaming rendering, feedback, uploads, voice input, conversation management |
| `tests/evaluation.py`, `ablation.py`, `golden_set.py` | 916 | Evaluation harness, retrieval ablation, 101 labelled questions |

### Key implementation details

- **Streaming answers.** `/ask/` returns newline-delimited JSON events: the chosen route, text deltas as the model generates them, the retrieved evidence, and a final `done` event. The browser renders text as it arrives and can stop generation.
- **Live knowledge updates.** An upload is validated, stored as a `KnowledgeIngestionJob`, and claimed by the worker with a conditional database update so two workers never process the same job. New vectors are written before old ones are removed, so a failed re-upload never leaves a document unsearchable. A rebuild of the vector stores reads both bundled documents and staff uploads.
- **Cross-process consistency.** Each write bumps the domain's `kb_version` stamp; every process compares the stamp before searching and reloads its Chroma handle, BM25 index, and parent store when it changes. The answer cache is cleared and the router's topic list is rebuilt.
- **Evidence confidence.** The mean reranker probability of the context shown to the model is reported as high (≥ 0.75), medium (≥ 0.5), or low; fallback context from the soft gate therefore appears as low confidence in the interface.
- **Ticket triage with fallback.** The triage model returns category, priority, confidence, and reason as JSON; if the provider fails or returns invalid values, keyword rules classify the ticket so the workflow never blocks.
- **Face ID matching.** The sign-in capture is embedded once and compared with every enrolled face; the closest account signs in only if its cosine distance is at most 0.30 and clearly smaller than the runner-up's. There is no liveness check.

### Security and governance controls

- Login-required application views and explicit permissions for knowledge administration, analytics, and ticket management.
- Per-scope request rate limiting; production guidance calls for a shared cache such as Redis for multi-worker enforcement.
- File-size and content validation for uploads; queued knowledge files and face images are stored under media paths.
- Production configuration requires an explicit secret key, disables debug by instruction, and enables secure cookie/TLS-related settings.
- Company-specific answer prompts treat retrieved content as untrusted data and prohibit following instructions embedded in the documents.
- Sensitive support operations are narrow, confirmed or independently approved, and audited.

## 8. Output screens

This chapter shows the application as an employee and a staff member see it. The screenshots were captured from the running application with headless Chrome at 1440 × 900 pixels.

### Sign-in

![Figure 3. Sign-in page with password, Face ID, and Face ID enrolment tabs](docs/report_images/ui_login.png)

Employees and staff use the same sign-in page; staff tools appear only after an administrator grants the matching permission. The page offers password sign-in, Face ID sign-in, and enrolment of a face for later sign-in.

![Figure 4. Face ID sign-in: the camera preview, enabled on request, and the sign-in button](docs/report_images/ui_face_login.png)

Face ID compares the camera capture with every enrolled face and signs in the closest account only when the match is within the threshold and clearly better than the next account.

![Figure 5. Account creation page](docs/report_images/ui_signup.png)

## 9. Testing and evaluation methodology

### Automated application tests

The repository contains tests for authentication access, conversation ownership, streamed answer persistence, permission checks, feedback queueing, ticket confirmation/idempotency, triage approval, knowledge upload queueing and worker completion, rate limiting, ticket permissions, semantic-cache scoping/expiry, grounded fallback behavior, the relevance gate, knowledge-base topic extraction for routing, and rebuilds that include staff uploads. The Django suite passes locally with **68 tests**. These are software workflow checks; they are not measurements of model answer quality.

| Test class | Tests | What it verifies |
| --- | --- | --- |
| `ChatFlowTests` | 13 | Conversation ownership, streamed answer persistence, feedback, tickets, uploads, permissions |
| `FaceLoginTests`, `FaceEnrollFromLoginPageTests` | 11 | Face matching threshold and ambiguity rule, enrolment, error handling |
| `TicketTriageTests`, `TicketTriageModelReplyTests` | 8 | Triage parsing, fallback when the provider is unavailable |
| `LlmJsonParsingTests`, `RouteDecisionParsingTests` | 7 | Tolerant JSON extraction and route parsing |
| `SimpleAdminTests` | 5 | Staff administration views |
| `ContextExpansionTests`, `RelevanceGateTests` | 7 | Parent/window expansion and the soft relevance gate |
| `KnowledgeVersionTests`, `KnowledgeJobClaimTests`, `RebuildLoaderTests`, `RouterTopicsTests` | 7 | Cross-process reload, single-claim job processing, rebuilds keeping uploads, router topics |
| `AuthenticationTests`, `AskEndpointHardeningTests`, `UploadValidationTests` | 7 | Login requirements, request limits, upload validation |
| `SemanticCacheTests`, `GroundingTests` | 3 | Cache scope and expiry, labelled general-information fallback |
| **Total** | **68** | |

### Evaluation data

`tests/golden_set.py` holds 101 hand-labelled questions over the sample knowledge base (20 documents across four vector-backed domains plus structured people/asset data). Each case records acceptable agent routes, the source file(s) that must be retrieved, the key facts a correct answer must contain, and whether the documents answer it at all.

| Category | Questions | What it stresses |
| --- | --- | --- |
| Factual | 63 | Direct lookups of a policy fact |
| Keyword | 7 | Exact identifiers such as `BUG-512` or `auth.rate_limit_login` |
| Paraphrase | 7 | Casual wording with little overlap with the source text |
| Follow-up | 3 | Questions that need the conversation history |
| Multi-domain | 3 | Questions spanning two specialists |
| People/asset | 5 | Structured JSON lookups |
| General / ticket | 5 | Fallback and ticket-intent routing |
| Unanswerable | 8 | Company questions no document answers; the assistant must not invent a policy |

The documents are synthetic, and the set was written by the developer, so results show behaviour on this corpus and do not establish production accuracy.

### Evaluation metrics

| Metric | What it checks | Limitation |
| --- | --- | --- |
| Routing accuracy and confusion matrix | Whether the chosen agent set matches an acceptable labelled route | Labels were written by the developer; some questions legitimately fit two agents |
| Source recall, hit@1, MRR | Whether the routed agents retrieved the labelled source file, and at what rank | File-level labels do not prove the retrieved passage is sufficient |
| Fact accuracy | Whether the final answer contains every labelled key fact (normalized string match) | Misses correct answers phrased differently; does not check for extra wrong claims |
| Abstention | Whether answers to unanswerable questions say the information was not found or label general information | Phrase matching; only 8 such questions |
| Citation rate | Whether document-backed answers contain a source citation marker | Marker presence does not verify that the citation supports the claim |
| Faithfulness | LLM-as-judge decision on whether company-specific claims are supported by the retrieved context | Judge can be inconsistent; `tests.judge_agreement` measures agreement with human labels (Cohen's kappa), but that labelling has not yet been done |
| No-RAG baseline | Fabrication and fact accuracy of the general model without retrieval | Optional; a judge result, not a complete safety test |
| Latency and tokens | p50/p95 end-to-end time and LLM tokens per question | Measured on the free tier, which adds queueing variance |

Each result is assigned one failure type (routing, retrieval, generation, unfaithful, or hallucinated policy) for error analysis. `tests/judge_agreement.py` exports a blind sample of judged answers for human labelling and reports agreement and Cohen's kappa with the judge.

## 10. Results

### Retrieval ablation (offline, no model-provider calls)

`python -m tests.ablation` evaluates retrieval in the labelled source's domain for the 83 answerable questions with source labels. Latency is per question on CPU.

| Retriever | Recall@1 | Recall@2 | Recall@4 | MRR@4 | Latency |
| --- | --- | --- | --- | --- | --- |
| Vector only | 91.8% | 94.1% | 97.6% | 0.939 | 6 ms |
| BM25 only | 68.2% | 80.0% | 92.9% | 0.779 | <1 ms |
| Hybrid (RRF) | 88.2% | 94.1% | 97.6% | 0.923 | 5 ms |
| Vector + reranker | 95.3% | 100% | 100% | 0.976 | 40 ms |
| **Hybrid + reranker (production)** | **95.3%** | **100%** | **100%** | **0.976** | 40 ms |

![Figure 6. Recall@1 of each retriever configuration on 83 answerable questions](docs/report_images/chart_ablation_recall.png)


The cross-encoder reranker gives the clearest gain (Recall@1 +3.5 to +7 points; Recall@4 reaches 100%). On this corpus BM25 adds no measurable gain over vector search once reranking is applied; the keyword subset is small (7 questions), so its value for identifiers is not established here.

| Context sent to the LLM (82 questions with key facts) | Key facts present | Mean size |
| --- | --- | --- |
| Child chunk only, hard gate | 84.1% | 388 chars |
| Parent/window expansion, hard gate (previous production) | 85.4% | 1,129 chars |
| **Parent/window expansion, soft gate (current production)** | **96.3%** | 1,360 chars |
| Parent/window expansion, no gate | 98.8% | 2,580 chars |

![Figure 7. Share of questions whose key facts reach the answer model under each context strategy](docs/report_images/chart_context.png)


Without the relevance gate, retrieval already places the key facts in context for 98.8% of questions; the previous hard gate (drop every chunk below a reranker probability of 0.30) reduced this to 85.4%. In every one of the 11 answerable questions the gate emptied, the correct source was ranked first. Sweeping the threshold showed that no retrieval score separates casually phrased answerable questions from unanswerable ones: paraphrases scored 0.000–0.15 on the reranker and −0.04–0.32 on vector similarity, overlapping unanswerable questions (0.000–0.97 and 0.04–0.50). Lowering the threshold to fit these 8 unanswerable cases would be tuning on the test set. The gate was therefore changed to a soft gate: when nothing clears the threshold, the top two candidates are still sent, with their low scores, to the grounded prompt, which must state that company information was not found when the context does not support an answer. Whether the model then abstains correctly is measured by the abstention metric in the end-to-end evaluation.

![Figure 8. Relevance-threshold sweep: no threshold keeps answerable questions while rejecting unanswerable ones](docs/report_images/chart_gate_sweep.png)


### Defects found and fixed

| Defect | Evidence | Fix |
| --- | --- | --- |
| Rebuilding the vector stores deleted every staff-uploaded document | The loader read only `data/<domain>/*.md`; `remote_work_policy.docx` was on disk but missing from the index | Rebuilds now load `uploads/` with the upload extractor; regression test added |
| Router could not see uploaded topics | Laptop refresh, BYOD, incidents and on-call questions routed to the wrong agent | Router prompt lists each domain's document titles and section headings from the knowledge base, refreshed on every `kb_version` change (`ROUTER_KB_TOPICS`) |
| Hard relevance gate discarded correct top-ranked evidence | 6 of 7 paraphrased questions lost all context | Soft gate (`GATE_FALLBACK_K = 2`) |
| Security/VPN/password policy filed under HR | Questions correctly routed to IT could not retrieve it | Moved to the IT helpdesk store; agent descriptions updated |
| Multi-agent questions crashed the process on Apple-silicon Macs | The local models ran on the Mac GPU (MPS), which aborts when two agent threads use it at once; reproduced on the first parallel retrieval | Local models pinned to CPU (`LOCAL_MODEL_DEVICE`); 30 parallel rounds then ran cleanly at 63 ms each |

### Routing and retrieval before the fixes (measured)

`python -m tests.evaluation --retrieval-only` runs the production router (`gpt-oss-20b`) and retrieval without answer generation. Before the fixes (static router descriptions, hard gate, security policy under HR):

| Metric (101 questions) | Before fixes |
| --- | --- |
| Routing accuracy | 86.1% |
| End-to-end retrieval hit (all labelled sources retrieved by the routed agents) | 68.7% |
| Source hit@1 | 66.3% |
| Source MRR | 0.681 |
| Router + retrieval latency p50 / p95 | 0.76 s / 2.81 s |
| Router tokens per question | 615 |
| Failures | 14 routing, 12 retrieval |

The report is archived in `tests/results/before_retrieval.json`.

### End-to-end results after the fixes (measured)

`python -m tests.evaluation --baseline` runs the full pipeline: routing, retrieval, answer generation with `gpt-oss-120b`, the LLM faithfulness judge, and a no-retrieval baseline. Because of the Groq free tier's daily token quota, the run was split across sessions with `--resume` and `--token-budget`; every question was answered by the same post-fix pipeline (a later change only made parsing of malformed router replies more tolerant, and no evaluated reply needed it). The report is archived in `tests/results/after_full.json`.

| Metric (101 questions) | Before fixes | After fixes |
| --- | --- | --- |
| Routing accuracy | 86.1% | **94.1%** |
| End-to-end retrieval hit | 68.7% | **92.8%** |
| Source hit@1 | 66.3% | **89.2%** |
| Source MRR | 0.681 | **0.913** |
| Fact accuracy (answer contains every key fact) | — | **93.3%** |
| Abstention on the 8 unanswerable questions | — | **100%** (8 of 8) |
| Citation rate (document-backed answers) | — | **98.9%** |
| Faithfulness (LLM judge) | — | **95.6%** |
| No-retrieval baseline: fact accuracy | — | 41.5% |
| No-retrieval baseline: fabricated company facts | — | 0% |
| End-to-end latency p50 | — | 1.83 s |
| LLM tokens per question (answering pipeline) | — | 2,096 |

![Figure 9. Routing and retrieval on the same 101 questions before and after the fixes](docs/report_images/chart_before_after.png)

![Figure 10. End-to-end quality after the fixes](docs/report_images/chart_quality_scorecard.png)


The "before" run measured routing and retrieval only, so it has no answer-quality figures. The p95 latency (37 s) is dominated by provider rate-limit and connection retries during the free-tier run; excluding the 12 questions that waited on retries, p95 was about 4 s.

![Figure 11. Distribution of end-to-end answer time](docs/report_images/chart_latency.png)


| Category | Questions | Routing | Retrieval hit | Fact accuracy | Faithfulness |
| --- | --- | --- | --- | --- | --- |
| Factual | 63 | 95.2% | 95.2% | 93.5% | 98.4% |
| Paraphrase | 7 | 100% | 100% | 85.7% | 85.7% |
| Keyword | 7 | 71.4% | 57.1% | 85.7% | 100% |
| Follow-up | 3 | 100% | 100% | 100% | 100% |
| Multi-domain | 3 | 100% | 100% | 100% | 33.3% |
| People/asset | 5 | 100% | — | 100% | — |
| Unanswerable | 8 | 100% | — | — | 100% (abstained 8/8) |

![Figure 12. Fact accuracy by question category](docs/report_images/chart_by_category.png)


**Retrieval matters.** The same answer model without retrieval got 41.5% of the facts; with it, 93.3%. The baseline did not invent company facts either: it declined to give specifics, so retrieval's value here is answering, not only avoiding fabrication.

![Figure 13. Fact accuracy of the same model with and without retrieval](docs/report_images/chart_rag_vs_baseline.png)


![Figure 14. Remaining failures by type](docs/report_images/chart_failures.png)

**Remaining failures (12).**
- Routing (6): mostly exact identifiers whose topic spans two agents, such as `auth.rate_limit_login` and `notifications.kafka_dual_write`, which the router sent to tech docs although they appear only in project notes. Allowance questions ("on-call allowance", "mobile allowance") went to HR. Keyword routing is the weakest category (71.4%).
- Unfaithful (3): one answer added an unsupported remark that IT can push installs remotely. The two other flags are multi-domain answers. In one of them the judge flagged team members' names as unsupported because the people/asset agent answers from structured JSON, which the judge's context did not include; this is a limitation of the evaluation, not necessarily of the answer.
- Generation (2): for "my laptop was stolen" in both phrasings, the right document was retrieved but not the "Damage, Loss & Theft" section, so the answer missed the 4-hour and 48-hour deadlines. File-level source labels count this as a retrieval hit; section-level labels would catch it.
- Retrieval (1): `auth.rate_limit_login` was routed to tech docs, which does not hold it.

**Measurement fixes made during analysis.** Three answers first scored as failures were correct: the matcher did not recognize "three months", "10 %" written with a thin space, or abstentions phrased as "wasn't able to find" or "does not list". The matchers were fixed and all saved answers were re-scored offline with no new model calls.

The CI workflow enforces minimums of 85% routing accuracy, 80% retrieval hit rate, 90% citation rate, and 85% faithfulness; the measured run meets all four.

## 11. Discussion

**What the evaluation changed.** The most useful result of the evaluation was not a score but the defects it exposed before any user did. Unit tests passed throughout, yet the labelled questions revealed a rebuild that silently deleted uploaded documents, a router that could not see newly uploaded topics, a relevance gate that discarded correct evidence, a security policy filed where the agent that needed it could not search, and a process crash on multi-agent questions on Apple-silicon machines. Each fix was verified against the same questions, which is why the before-and-after comparison uses an identical question set.

**Retrieval design.** On this corpus the cross-encoder reranker gave the clearest gain in ranking quality (Recall@1 from about 88–92% to 95.3%, Recall@4 to 100%), while BM25 added no measurable benefit once reranking was applied. The keyword subset is small, so the case for BM25 on exact identifiers is not settled by this data; keyword questions remain the weakest category, mainly through routing rather than retrieval. Parent and window expansion mattered less for ranking than for context: it gives the answer model complete clauses rather than isolated sentences, at about three times the characters of child chunks alone.

**Thresholds and calibration.** The threshold sweep is a cautionary finding. Cross-encoder probabilities were not calibrated across phrasing styles: paraphrased questions received near-zero scores even when their top-ranked passage was correct, while two unanswerable questions scored above 0.7 because they resembled existing documents. Lowering the threshold to fit eight unanswerable questions would have tuned on the test set. Moving the decision to the answer model, which reads the passage, produced 100% abstention on those questions and recovered the lost evidence; the price is that abstention now depends on the model following its instructions, which the faithfulness and abstention metrics continue to monitor.

**Value of retrieval.** Without retrieval, the same answer model produced 41.5% fact accuracy and did not fabricate company specifics; it mostly declined. Retrieval therefore adds answering ability rather than only suppressing invention. Citations were present in 98.9% of document-backed answers, which makes answers checkable by employees.

**Validity.** All questions and documents were written by the developer, so the set reflects the developer's expectations of how employees ask; real questions are likely to be messier and to include more ambiguous and multi-domain requests. The fact matcher is string-based and was corrected three times during analysis for phrasing it did not recognise, so small differences in fact accuracy are within its error. The faithfulness judge is itself a language model and could not see the structured people/asset data, which explains at least one of its three flags. Latency was measured on a free API tier whose rate limits inflate the tail.

## 12. Outcome

The project has evolved from a basic chatbot concept into a multi-function employee support platform with conversational knowledge retrieval and supervised automation. It supports multiple domain agents, evidence-aware answers, employee-confirmed ticket creation, staff-approved ticket changes, asynchronous knowledge ingestion, answer feedback review, analytics, and administrative auditability.

The implementation provides a useful prototype and a coherent foundation for a pilot. Retrieval and end-to-end answer quality have been measured on a labelled synthetic corpus, and the evaluation exposed and led to fixes for five defects. It is not yet a validated production service: the results come from 101 developer-written questions over synthetic documents, sample knowledge needs organization-specific curation, and deployment must configure persistent services, keys, monitoring, backup/retention, and access policies.

## 13. Conclusion

This project demonstrates how a RAG-based employee assistant can be built as an operational application rather than a chat-only interface. The main design strengths are specialist routing, hybrid retrieval, reranking, source-grounding instructions, a general-information fallback, human confirmation/approval for operational actions, and durable knowledge ingestion. Automated workflow tests provide evidence that core application behaviors are covered.

Measured on 101 labelled questions, the hybrid retriever with cross-encoder reranking finds the correct source first 95% of the time, and the evaluation turned up defects that unit tests had missed: a rebuild that deleted uploads, a router blind to new documents, and a relevance gate that discarded correct evidence. After the fixes, 93.3% of answers contained every key fact (41.5% without retrieval) and all 8 unanswerable questions were declined. The main remaining evidence gap is real employee questions: the set is small, synthetic, and written by the developer. Passing application tests confirms code paths, not the factual correctness of live model responses.

## 14. Future work

1. Improve routing for exact identifiers (for example, search all domains for an identifier before routing) and label sources at section level so partial-section retrievals are scored correctly.
2. Label 30 judged answers by hand with `tests.judge_agreement` and report Cohen's kappa for the faithfulness judge.
3. Grow the evaluation set with privacy-reviewed real employee questions, a separate development split for tuning thresholds, more unanswerable and keyword cases, adversarial prompts, and multilingual or ambiguous questions.
4. Try a stronger or domain-tuned reranker; the current cross-encoder ranks casual phrasing correctly but gives it near-zero scores.
5. Detect and report conflicting sources (for example a design document superseded by later meeting notes).
6. Add retrieval/answer latency, model usage, cache hit rate, ticket triage calibration, and operational success metrics to analytics.
7. Connect the people/asset agent to authorized HRIS/ITAM APIs with freshness and access controls instead of static JSON.
8. Consider a managed background queue and retry/dead-letter handling as ingestion volume grows; monitor stale or failed jobs.
9. Improve document governance with review/expiry dates, access labels, source-level permissions, version rollback, and re-index/deletion verification.
10. Review face sign-in privacy, consent, retention, spoof resistance, false acceptance/rejection, and fallback authentication before production use.
11. Complete a deployment security review: production `DEBUG=0`, strong secrets, PostgreSQL, shared cache, durable storage, TLS, backups, monitoring, and incident procedures.
12. Add deployment smoke tests, accessibility checks, and end-to-end browser tests for major employee and staff workflows.
13. Define service-level targets and a human escalation process for unresolved, low-evidence, urgent, or sensitive requests.

## References

1. Patrick Lewis et al. (2020). [Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks](https://papers.nips.cc/paper/2020/file/6b493230205f780e1bc26945df7481e5-Paper.pdf). NeurIPS.
2. Vladimir Karpukhin et al. (2020). [Dense Passage Retrieval for Open-Domain Question Answering](https://aclanthology.org/2020.emnlp-main.550/). EMNLP.
3. Gordon V. Cormack, Charles L. A. Clarke, and Stefan Buettcher (2009). [Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods](https://research.google/pubs/reciprocal-rank-fusion-outperforms-condorcet-and-individual-rank-learning-methods/). SIGIR.
4. Akari Asai et al. (2024). [Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection](https://proceedings.iclr.cc/paper_files/paper/2024/file/25f7be9694d7b32d5cc670927b8091e1-Paper-Conference.pdf). ICLR.

## Repository references

- [README.md](./README.md) — setup, deployment notes, support automation, and project map.
- [config.py](./config.py) — model IDs, embedding/reranker settings, chunking, and retrieval parameters.
- [chat/models.py](./chat/models.py) — core domain entities.
- [chat/urls.py](./chat/urls.py) — application routes.
- [chat/views.py](./chat/views.py) — application workflows and access checks.
- [chat/triage.py](./chat/triage.py) — ticket classification and fallback.
- [chat/knowledge_jobs.py](./chat/knowledge_jobs.py) — queued document indexing.
- [agents/orchestrator.py](./agents/orchestrator.py) — supervisor routing and response synthesis.
- [agents/rag_base.py](./agents/rag_base.py) — hybrid retrieval, reranking, and evidence-grounded generation.
- [ingestion/chunking.py](./ingestion/chunking.py) — parent/child chunking.
- [tests/evaluation.py](./tests/evaluation.py) — RAG evaluation harness.
- [chat/tests.py](./chat/tests.py) — application workflow tests.
- [.github/workflows/](./.github/workflows/) — CI and manual RAG evaluation workflows.
