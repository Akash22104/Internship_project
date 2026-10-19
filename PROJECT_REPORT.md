# Multi-Agent RAG Employee Assistant

## Project report

**Project type:** Employee support and knowledge operations platform  
**Application framework:** Django 5.2  
**AI orchestration:** LangGraph and LangChain  
**Primary language:** Python  
**Report date:** 19 October 2026

## Executive summary

The Multi-Agent RAG Employee Assistant is an internal employee support platform. Its web interface includes conversational question answering, but the product also handles support ticket creation and governance, document ingestion, knowledge-base administration, employee and asset lookup, feedback review, analytics, and audit events.

The answer system routes requests to specialist agents. Four agents retrieve evidence from domain-specific documents; an expert and asset agent reads structured directory and inventory files; a general agent handles non-company questions. Document-backed answers are designed to cite sources and avoid presenting unsupported statements as company policy. The ticketing and knowledge-management workflows include human confirmation or staff review at important decision points.

This report describes the implementation in the repository. The project has automated Django tests and an AI evaluation harness. The test suite has been reported as passing locally (20 tests); a live, model-backed RAG evaluation has not yet produced a measured score in the available project evidence. Therefore, this report does not claim an accuracy, faithfulness, or retrieval result.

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

## 6. Methodology

### Knowledge preparation

The repository contains example HR, IT, technical, project, and people/asset data. Document formats are loaded through the ingestion layer and split into two levels. Natural-boundary parent chunks are up to 1,600 characters. Child chunks used for search are up to 350 characters with 80-character overlap. Child metadata links each hit back to its source and parent offsets.

### Retrieval and generation

- **Vector store:** Chroma, organized by the four document-backed domains.
- **Default embeddings:** `sentence-transformers/all-MiniLM-L6-v2`, run locally. Voyage AI `voyage-3.5-lite` is an optional alternative that requires enabling in configuration and rebuilding the vector stores.
- **Lexical retrieval:** BM25 over indexed child chunks.
- **Fusion:** Reciprocal Rank Fusion over vector and BM25 candidate lists.
- **Reranker:** `cross-encoder/ms-marco-MiniLM-L-6-v2`, run locally when available; retrieval falls back to the fused order if it cannot be loaded.
- **Generation/routing:** Groq-hosted `openai/gpt-oss-20b` for routing/fusion and `openai/gpt-oss-120b` for specialist answers, as configured in `config.py`.
- **Cache:** Per-user scoped semantic answer cache for near-duplicate questions, with configurable similarity threshold, capacity, and TTL.

No project-specific fine-tuning is declared in the code. The ML/AI contribution is system-level orchestration and retrieval engineering around pre-trained models, plus deterministic ticket-triage fallback rules.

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

### Security and governance controls

- Login-required application views and explicit permissions for knowledge administration, analytics, and ticket management.
- Per-scope request rate limiting; production guidance calls for a shared cache such as Redis for multi-worker enforcement.
- File-size and content validation for uploads; queued knowledge files and face images are stored under media paths.
- Production configuration requires an explicit secret key, disables debug by instruction, and enables secure cookie/TLS-related settings.
- Company-specific answer prompts treat retrieved content as untrusted data and prohibit following instructions embedded in the documents.
- Sensitive support operations are narrow, confirmed or independently approved, and audited.

## 8. Results

### Verified implementation evidence

The repository contains tests for authentication access, conversation ownership, streamed answer persistence, permission checks, feedback queueing, ticket confirmation/idempotency, triage approval, knowledge upload queueing and worker completion, rate limiting, ticket permissions, semantic-cache scoping/expiry, and grounded fallback behavior.

The available project record reports the Django test suite passing locally with **20 tests**, and the Django configuration and migration checks passing. These are software workflow checks; they are not measurements of model answer quality.

### AI-quality results

No numeric routing, retrieval-hit, citation, or faithfulness scores are reported here because the live model-backed evaluation has not been run in the evidence available for this report. The evaluation command writes `tests/eval_report.json` when executed. Its 22-question golden set spans HR, IT, technical docs, project knowledge, people/assets, general questions, ticket intent, and mixed-domain questions.

The workflow is configured to enforce minimums of 85% routing accuracy, 80% expected-specialist retrieval hits, 90% source citation rate, and 85% LLM-judged faithfulness. These are target thresholds, not achieved results. The workflow requires repository variable `ENABLE_RAG_EVAL=true` and secret `GROQ_API_KEY`; the judge and generation calls may incur provider usage costs.

## 9. Evaluation plan and interpretation

The model-backed harness in `tests/evaluation.py` evaluates each golden question for:

| Metric | What it checks | Limitation |
| --- | --- | --- |
| Routing accuracy | Whether actual agent set matches an acceptable expected route | A small hand-authored set may not represent real query distribution |
| Retrieval hit rate | Whether an expected document-backed specialist returned context chunks | A hit does not prove that the retrieved passage is sufficient or correct |
| Citation rate | Whether document-backed answer text contains a source citation marker | Marker presence does not verify that the citation supports the claim |
| Faithfulness | LLM-as-judge decision on whether company-specific answer claims are supported by retrieved context | Judge assessments can be inconsistent and should be spot-checked by people |
| No-RAG fabrication comparison (optional) | Whether a general model answer invents company-specific facts | This is an optional baseline and judge result, not a complete safety test |

The current harness is an initial regression gate. A stronger production evaluation should add a larger, versioned set of real but privacy-reviewed employee questions; source-level relevance labels; answer correctness and completeness review by domain experts; subgroup/error analysis; latency and cost tracking; cache-on/cache-off comparisons; and periodic manual review of judge disagreements. Evaluation data should remain de-identified and access-controlled.

## 10. Outcome

The project has evolved from a basic chatbot concept into a multi-function employee support platform with conversational knowledge retrieval and supervised automation. It supports multiple domain agents, evidence-aware answers, employee-confirmed ticket creation, staff-approved ticket changes, asynchronous knowledge ingestion, answer feedback review, analytics, and administrative auditability.

The implementation provides a useful prototype and a coherent foundation for a pilot. Its outcome is not yet a validated production service: model quality metrics have not been measured, sample knowledge needs organization-specific curation, and deployment must configure persistent services, keys, monitoring, backup/retention, and access policies.

## 11. Conclusion

This project demonstrates how a RAG-based employee assistant can be built as an operational application rather than a chat-only interface. The main design strengths are specialist routing, hybrid retrieval, reranking, source-grounding instructions, a general-information fallback, human confirmation/approval for operational actions, and durable knowledge ingestion. Automated workflow tests provide evidence that core application behaviors are covered.

The central remaining evidence gap is end-to-end model quality: the evaluation pipeline exists, but its scores must be produced and reviewed on the configured model and knowledge corpus. Passing application tests confirms code paths, not the factual correctness of live model responses.

## 12. Future work

1. Run the RAG golden-set evaluation with a configured Groq key and archive the JSON report; investigate failures before treating thresholds as a release gate.
2. Expand the evaluation dataset with reviewed examples, expected sources, answer requirements, adversarial prompts, and multilingual/ambiguous cases.
3. Add human review for the LLM judge and measure agreement between reviewers and automated judgments.
4. Add retrieval/answer latency, model usage, cache hit rate, ticket triage calibration, and operational success metrics to analytics.
5. Connect the people/asset agent to authorized HRIS/ITAM APIs with freshness and access controls instead of static JSON.
6. Consider a managed background queue and retry/dead-letter handling as ingestion volume grows; monitor stale or failed jobs.
7. Improve document governance with review/expiry dates, access labels, source-level permissions, version rollback, and re-index/deletion verification.
8. Review face sign-in privacy, consent, retention, spoof resistance, false acceptance/rejection, and fallback authentication before production use.
9. Complete a deployment security review: production `DEBUG=0`, strong secrets, PostgreSQL, shared cache, durable storage, TLS, backups, monitoring, and incident procedures.
10. Add deployment smoke tests, accessibility checks, and end-to-end browser tests for major employee and staff workflows.
11. Define service-level targets and a human escalation process for unresolved, low-evidence, urgent, or sensitive requests.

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
