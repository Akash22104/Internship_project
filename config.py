import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT_DIR = Path(__file__).parent
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT_DIR / "data"))
CHROMA_DIR = Path(os.environ.get("CHROMA_DIR", ROOT_DIR / "chroma_db"))

GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
VOYAGE_API_KEY = os.environ.get("VOYAGE_API_KEY")

# Voyage's free tier is capped at 3 requests/minute without a payment method on file, which is too
# low for interactive chat use. Set this to True once billing is set up on the Voyage account to
# switch the embeddings over.
USE_VOYAGE_EMBEDDINGS = False

# Fast/cheap model for intent routing, larger model for the specialist agents' actual answers.
# Groq retired the previous Llama model IDs on 2026-08-16. These GPT-OSS models
# are the documented replacements and remain available on the developer plan.
ORCHESTRATOR_MODEL = "openai/gpt-oss-20b"
AGENT_MODEL = "openai/gpt-oss-120b"

CHUNK_SIZE = 800  # legacy single-level size (kept for reference)
CHUNK_OVERLAP = 120

# Two-level (parent/child) chunking. Parents are split at natural boundaries (markdown
# headers, paragraphs, sentences) and are what the LLM reads; small overlapping children
# are what gets embedded and searched.
PARENT_CHUNK_SIZE = 1600
CHILD_CHUNK_SIZE = 350
CHILD_CHUNK_OVERLAP = 80
NATURAL_SEPARATORS = ["\n## ", "\n### ", "\n\n", "\n", ". ", " ", ""]

# Sentence-window retrieval: a child hit is expanded by this many characters of its
# parent on each side. Parents at/below PARENT_FULL_THRESHOLD are sent whole instead.
WINDOW_CHARS = 400
PARENT_FULL_THRESHOLD = 1200

# Retrieval pipeline: hybrid search fetches RETRIEVAL_FETCH_K candidates (vector + BM25,
# fused with reciprocal-rank fusion), a cross-encoder reranks them, and the top RETRIEVAL_K
# that clear RELEVANCE_THRESHOLD are handed to the LLM.
RETRIEVAL_K = 4
RETRIEVAL_FETCH_K = 12  # candidates reranked per question; lower = faster CPU rerank
USE_RERANKER = True  # set False for fastest responses (skips cross-encoder + gating)
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
# Device for the local embedding and reranker models. Multi-agent questions run agents in parallel
# threads, and Apple's MPS (Mac GPU) backend aborts the process when two threads use it at once.
# Both models are small enough that CPU inference stays fast, so CPU is the safe default.
LOCAL_MODEL_DEVICE = os.environ.get("LOCAL_MODEL_DEVICE", "cpu")
RELEVANCE_THRESHOLD = 0.30  # min sigmoid(cross-encoder score); chunks below are dropped
# When no chunk clears RELEVANCE_THRESHOLD, still send this many top-ranked chunks to the grounded
# prompt, which refuses claims the context doesn't support. The cross-encoder scores casual
# phrasing ("someone nicked my laptop") near 0 even when its top hit is correct, so a hard gate
# discarded right answers (see tests.ablation). 0 restores the hard gate.
GATE_FALLBACK_K = int(os.environ.get("GATE_FALLBACK_K", "2"))

# Show the router each domain's document titles and section headings, read from the knowledge
# base, so newly uploaded topics (e.g. a BYOD policy under IT) are routed to the agent that holds
# them. Static descriptions alone sent such questions elsewhere. "0" restores static routing.
ROUTER_KB_TOPICS = os.environ.get("ROUTER_KB_TOPICS", "1") != "0"

# Semantic answer cache: near-duplicate questions are answered instantly from memory.
USE_SEMANTIC_CACHE = True
SEMANTIC_CACHE_THRESHOLD = 0.95  # min cosine similarity to count as the same question
SEMANTIC_CACHE_MAX_ENTRIES = 200
SEMANTIC_CACHE_TTL_SECONDS = int(os.environ.get("SEMANTIC_CACHE_TTL_SECONDS", "3600"))

# A deliberately modest default keeps document parsing and local embedding work bounded.
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
MAX_EXTRACTED_TEXT_CHARS = int(os.environ.get("MAX_EXTRACTED_TEXT_CHARS", "1000000"))

# Longest question accepted by /ask/. Each question feeds two model calls, so this bounds cost.
MAX_QUESTION_CHARS = int(os.environ.get("MAX_QUESTION_CHARS", "4000"))

# Per-process development defaults. Configure Django with a shared cache in production so
# limits are enforced consistently across Gunicorn workers and application instances.
ASK_RATE_LIMIT = int(os.environ.get("ASK_RATE_LIMIT", "20"))
ASK_RATE_WINDOW_SECONDS = int(os.environ.get("ASK_RATE_WINDOW_SECONDS", "60"))
AUTH_RATE_LIMIT = int(os.environ.get("AUTH_RATE_LIMIT", "5"))
AUTH_RATE_WINDOW_SECONDS = int(os.environ.get("AUTH_RATE_WINDOW_SECONDS", "300"))
SIGNUP_RATE_LIMIT = int(os.environ.get("SIGNUP_RATE_LIMIT", "3"))
SIGNUP_RATE_WINDOW_SECONDS = int(os.environ.get("SIGNUP_RATE_WINDOW_SECONDS", "3600"))

# Domains that are backed by a Chroma vector store (loaded from data/<domain>/*)
VECTOR_DOMAINS = ["hr_policy", "it_helpdesk", "tech_docs", "project_knowledge"]

EMPLOYEES_PATH = DATA_DIR / "people_assets" / "employees.json"
ASSETS_PATH = DATA_DIR / "people_assets" / "assets.json"


@lru_cache(maxsize=None)
def get_llm(model_name: str, temperature: float = 0):
    from langchain_groq import ChatGroq

    return ChatGroq(model=model_name, api_key=GROQ_API_KEY, temperature=temperature)


@lru_cache(maxsize=1)
def get_embeddings():
    """Voyage AI if explicitly enabled (see USE_VOYAGE_EMBEDDINGS), otherwise local sentence-transformers.

    Cached so the 4 vector-backed agents share one embeddings instance instead of each
    loading its own copy of the local model.
    """
    if USE_VOYAGE_EMBEDDINGS and VOYAGE_API_KEY:
        from langchain_voyageai import VoyageAIEmbeddings

        return VoyageAIEmbeddings(voyage_api_key=VOYAGE_API_KEY, model="voyage-3.5-lite")

    from langchain_huggingface import HuggingFaceEmbeddings

    return HuggingFaceEmbeddings(
        model_name="sentence-transformers/all-MiniLM-L6-v2", model_kwargs={"device": LOCAL_MODEL_DEVICE}
    )


@lru_cache(maxsize=1)
def get_reranker():
    """Cross-encoder reranker (runs locally), or None if disabled/unavailable.

    Cached so all agents share one model instance. ~80MB download on first use.
    """
    if not USE_RERANKER:
        return None
    try:
        from sentence_transformers import CrossEncoder

        return CrossEncoder(RERANKER_MODEL, device=LOCAL_MODEL_DEVICE)
    except Exception:
        return None
