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

This report describes the implementation in the repository. The project has 51 passing Django tests, a 101-question labelled evaluation set, an offline retrieval ablation, and a model-backed evaluation harness. Measured retrieval and routing results, and the defects they exposed and the fixes applied, are reported in Section 8. End-to-end answer quality (fact accuracy, faithfulness, abstention) after the fixes is pending a full model-backed run; Section 8 states which numbers are measured and which are not.

## 1. Problem statement

Employees often need to search multiple sources for HR rules, IT troubleshooting steps, technical documentation, project decisions, people with specific expertise, or available equipment. Information spread across documents and directories increases time-to-answer and can lead to inconsistent support responses. A generic chatbot alone is insufficient for this environment: it can make up company-specific details, and it cannot safely create or update operational records without workflow controls.

The project addresses this by combining internal knowledge retrieval with specialist routing and operational workflows. It aims to make internal answers discoverable and traceable while keeping consequential support actions reviewable by employees or staff.

## 2. Objectives

1. Answer company-specific questions using the relevant internal knowledge source and show source references.
2. Route requests to the smallest relevant specialist set, including multi-domain questions.
3. Avoid presenting unsupported company-specific details as fact; use a clearly labelled general-information fallback when appropriate.
4. Support explicit IT ticket submission, ticket tracking, comments, and staff-managed status/priority changes.
7. Add AI ticket triage while retaining employee confirmation and staff approval for priority changes.
8. Let authorized staff add, update, review, index, and remove knowledge documents without rebuilding all vector stores.
9. Capture negative feedback for human review and curate examples for evaluation.
10. Provide operational analytics, audit events, access controls, and regression checks.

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

The repository contains tests for authentication access, conversation ownership, streamed answer persistence, permission checks, feedback queueing, ticket confirmation/idempotency, triage approval, knowledge upload queueing and worker completion, rate limiting, ticket permissions, semantic-cache scoping/expiry, grounded fallback behavior, the relevance gate, knowledge-base topic extraction for routing, and rebuilds that include staff uploads. The Django suite passes locally with **51 tests**. These are software workflow checks; they are not measurements of model answer quality.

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

### Retrieval ablation (offline, no model-provider calls)

`python -m tests.ablation` evaluates retrieval in the labelled source's domain for the 83 answerable questions with source labels.

| Retriever | Recall@1 | Recall@2 | Recall@4 | MRR@4 | Latency |
| --- | --- | --- | --- | --- | --- |
| Vector only | 91.8% | 94.1% | 97.6% | 0.939 | 6 ms |
| BM25 only | 68.2% | 80.0% | 92.9% | 0.779 | <1 ms |
| Hybrid (RRF) | 88.2% | 94.1% | 97.6% | 0.923 | 5 ms |
| Vector + reranker | 95.3% | 100% | 100% | 0.976 | 27 ms |
| **Hybrid + reranker (production)** | **95.3%** | **100%** | **100%** | **0.976** | 25 ms |

The cross-encoder reranker gives the clearest gain (Recall@1 +3.5 to +7 points; Recall@4 reaches 100%). On this corpus BM25 adds no measurable gain over vector search once reranking is applied; the keyword subset is small (7 questions), so its value for identifiers is not established here.

| Context sent to the LLM (82 questions with key facts) | Key facts present | Mean size |
| --- | --- | --- |
| Child chunk only, hard gate | 84.1% | 388 chars |
| Parent/window expansion, hard gate (previous production) | 85.4% | 1,129 chars |
| **Parent/window expansion, soft gate (current production)** | **96.3%** | 1,360 chars |
| Parent/window expansion, no gate | 98.8% | 2,580 chars |

Without the relevance gate, retrieval already places the key facts in context for 98.8% of questions; the previous hard gate (drop every chunk below a reranker probability of 0.30) reduced this to 85.4%. In every one of the 11 answerable questions the gate emptied, the correct source was ranked first. Sweeping the threshold showed that no retrieval score separates casually phrased answerable questions from unanswerable ones: paraphrases scored 0.000–0.15 on the reranker and −0.04–0.32 on vector similarity, overlapping unanswerable questions (0.000–0.97 and 0.04–0.50). Lowering the threshold to fit these 8 unanswerable cases would be tuning on the test set. The gate was therefore changed to a soft gate: when nothing clears the threshold, the top two candidates are still sent, with their low scores, to the grounded prompt, which must state that company information was not found when the context does not support an answer. Whether the model then abstains correctly is measured by the abstention metric in the end-to-end evaluation.

### Defects found and fixed

| Defect | Evidence | Fix |
| --- | --- | --- |
| Rebuilding the vector stores deleted every staff-uploaded document | The loader read only `data/<domain>/*.md`; `remote_work_policy.docx` was on disk but missing from the index | Rebuilds now load `uploads/` with the upload extractor; regression test added |
| Router could not see uploaded topics | Laptop refresh, BYOD, incidents and on-call questions routed to the wrong agent | Router prompt lists each domain's document titles and section headings from the knowledge base, refreshed on every `kb_version` change (`ROUTER_KB_TOPICS`) |
| Hard relevance gate discarded correct top-ranked evidence | 6 of 7 paraphrased questions lost all context | Soft gate (`GATE_FALLBACK_K = 2`) |
| Security/VPN/password policy filed under HR | Questions correctly routed to IT could not retrieve it | Moved to the IT helpdesk store; agent descriptions updated |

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

### End-to-end results after the fixes (pending)

The full evaluation (`python -m tests.evaluation --baseline`) adds answer generation with `gpt-oss-120b`, the LLM faithfulness judge, and the no-retrieval baseline. It needs more than one day of the Groq free tier's 200,000-token daily quota for `gpt-oss-120b`, so it saves progress after each question and continues with `--resume`. No post-fix accuracy, faithfulness, abstention, or baseline figures are claimed until that run completes.

The CI workflow enforces minimums of 85% routing accuracy, 80% retrieval hit rate, 90% citation rate, and 85% faithfulness. These are targets, not achieved results.

## 9. Evaluation method and interpretation

| Metric | What it checks | Limitation |
| --- | --- | --- |
| Routing accuracy and confusion matrix | Whether the chosen agent set matches an acceptable labelled route | Labels were written by the developer; some questions legitimately fit two agents |
| Source recall, hit@1, MRR | Whether the routed agents retrieved the labelled source file, and at what rank | File-level labels do not prove the retrieved passage is sufficient |
| Fact accuracy | Whether the final answer contains every labelled key fact (normalized string match) | Misses correct answers phrased differently; does not check for extra wrong claims |
| Abstention | Whether answers to unanswerable questions say the information was not found or label general information | Phrase matching; only 8 such questions |
| Citation rate | Whether document-backed answers contain a source citation marker | Marker presence does not verify that the citation supports the claim |
| Faithfulness | LLM-as-judge decision on whether company-specific claims are supported by the retrieved context | Judge can be inconsistent; checked against human labels with `tests.judge_agreement` (Cohen's kappa) |
| No-RAG baseline | Fabrication and fact accuracy of the general model without retrieval | Optional; a judge result, not a complete safety test |
| Latency and tokens | p50/p95 end-to-end time and LLM tokens per question | Measured on the free tier, which adds queueing variance |

Each result is assigned one failure type (routing, retrieval, generation, unfaithful, or hallucinated policy) for error analysis. `tests/judge_agreement.py` exports a blind sample of judged answers for human labelling and reports agreement and Cohen's kappa with the judge.

## 10. Outcome

The project has evolved from a basic chatbot concept into a multi-function employee support platform with conversational knowledge retrieval and supervised automation. It supports multiple domain agents, evidence-aware answers, employee-confirmed ticket creation, staff-approved ticket changes, asynchronous knowledge ingestion, answer feedback review, analytics, and administrative auditability.

The implementation provides a useful prototype and a coherent foundation for a pilot. Retrieval quality has been measured on a labelled synthetic corpus, and the evaluation exposed and led to fixes for four defects. It is not yet a validated production service: end-to-end answer quality after the fixes is still to be measured, sample knowledge needs organization-specific curation, and deployment must configure persistent services, keys, monitoring, backup/retention, and access policies.

## 11. Conclusion

This project demonstrates how a RAG-based employee assistant can be built as an operational application rather than a chat-only interface. The main design strengths are specialist routing, hybrid retrieval, reranking, source-grounding instructions, a general-information fallback, human confirmation/approval for operational actions, and durable knowledge ingestion. Automated workflow tests provide evidence that core application behaviors are covered.

Measured on 101 labelled questions, the hybrid retriever with cross-encoder reranking finds the correct source first 95% of the time, and the evaluation turned up defects that unit tests had missed: a rebuild that deleted uploads, a router blind to new documents, and a relevance gate that discarded correct evidence. The remaining evidence gap is end-to-end answer quality after these fixes, which the resumable evaluation will produce. Passing application tests confirms code paths, not the factual correctness of live model responses.

## 12. Future work

1. Complete the post-fix end-to-end evaluation, archive the report, and compare it with the pre-fix routing and retrieval results.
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
