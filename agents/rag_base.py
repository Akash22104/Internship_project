"""Shared retrieval + answer logic used by every vector-backed specialist agent.

Retrieval pipeline (per question):
1. Hybrid search — vector similarity (Chroma) AND BM25 keyword scoring, fused with
   reciprocal-rank fusion (RRF). Exact terms (error codes, form names) match via BM25
   even when embeddings miss them.
2. Reranking — a local cross-encoder scores every (question, chunk) pair and keeps the
   top RETRIEVAL_K. Much more precise than raw embedding distance.
3. Relevance gating — chunks scoring below RELEVANCE_THRESHOLD are dropped. If none
   survive, the agent says the documents don't cover it (then answers from clearly
   marked general knowledge) instead of hallucinating from irrelevant context.
"""

import math
from dataclasses import dataclass, field

from langchain_chroma import Chroma
from langchain_core.documents import Document

from config import (
    AGENT_MODEL,
    CHROMA_DIR,
    RELEVANCE_THRESHOLD,
    RETRIEVAL_FETCH_K,
    RETRIEVAL_K,
    get_embeddings,
    get_llm,
    get_reranker,
)

SYSTEM_PROMPT = """You are a specialist assistant for "{description}" at this company.

Answer the employee's question. Prefer the company context provided below; cite which source
document each fact from it comes from using the [source: <filename>] format inline.

If the context doesn't cover the question (or only partially covers it), still answer using your
own general knowledge — but clearly mark that part, e.g. start it with "From general knowledge
(not company documents):". Never invent company-specific facts (policies, names, numbers, URLs)
that aren't in the context.

Context:
{context}
"""

NO_CONTEXT_PROMPT = """You are a specialist assistant for "{description}" at this company.

No sufficiently relevant company documents were found for this question. Answer it from your own
general knowledge, and note that the answer is general knowledge rather than company
policy/documentation. Never invent company-specific facts (policies, names, numbers, URLs)."""

RRF_K = 60  # standard reciprocal-rank-fusion constant


@dataclass
class AgentResult:
    answer: str
    sources: list[str] = field(default_factory=list)
    chunks: list[dict] = field(default_factory=list)  # [{"source", "text", "score"?}, ...]


class HybridRetriever:
    """Vector + BM25 keyword retrieval fused with reciprocal-rank fusion.

    Equivalent to LangChain's EnsembleRetriever(BM25Retriever, vector retriever), but the
    BM25 index is refreshable so live document uploads become keyword-searchable
    immediately (call .refresh() after adding documents to the collection).
    """

    def __init__(self, vectordb: Chroma, fetch_k: int):
        self.vectordb = vectordb
        self.fetch_k = fetch_k
        self._bm25 = None
        self._docs: list[Document] = []
        self.refresh()

    def refresh(self) -> None:
        """(Re)build the in-memory BM25 index from the Chroma collection's documents."""
        data = self.vectordb.get()
        texts = data.get("documents") or []
        metas = data.get("metadatas") or []
        self._docs = [Document(page_content=t, metadata=m or {}) for t, m in zip(texts, metas)]
        if self._docs:
            from rank_bm25 import BM25Okapi

            self._bm25 = BM25Okapi([d.page_content.lower().split() for d in self._docs])
        else:
            self._bm25 = None

    def _bm25_search(self, question: str) -> list[Document]:
        if self._bm25 is None:
            return []
        scores = self._bm25.get_scores(question.lower().split())
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        return [self._docs[i] for i in order[: self.fetch_k] if scores[i] > 0]

    def invoke(self, question: str) -> list[Document]:
        vector_docs = self.vectordb.similarity_search(question, k=self.fetch_k)
        bm25_docs = self._bm25_search(question)

        # Reciprocal-rank fusion across the two ranked lists.
        fused: dict[tuple, list] = {}
        for ranked_list in (vector_docs, bm25_docs):
            for rank, doc in enumerate(ranked_list):
                key = (doc.metadata.get("source"), doc.page_content)
                entry = fused.setdefault(key, [0.0, doc])
                entry[0] += 1.0 / (RRF_K + rank + 1)

        ranked = sorted(fused.values(), key=lambda entry: entry[0], reverse=True)
        return [doc for _, doc in ranked[: self.fetch_k]]


def _rerank_and_gate(question: str, docs: list[Document]) -> list[tuple[Document, float | None]]:
    """Cross-encoder rerank to the top RETRIEVAL_K, dropping chunks below RELEVANCE_THRESHOLD.

    Returns [(doc, relevance 0..1), ...]. If no reranker is available, falls back to the
    fused hybrid order with no gating (scores are None).
    """
    reranker = get_reranker()
    if reranker is None or not docs:
        return [(doc, None) for doc in docs[:RETRIEVAL_K]]

    raw_scores = reranker.predict([(question, doc.page_content) for doc in docs])
    probs = [1.0 / (1.0 + math.exp(-float(s))) for s in raw_scores]
    ranked = sorted(zip(docs, probs), key=lambda pair: pair[1], reverse=True)
    return [(doc, prob) for doc, prob in ranked[:RETRIEVAL_K] if prob >= RELEVANCE_THRESHOLD]


def make_rag_agent(domain: str, description: str):
    vectordb = Chroma(
        collection_name=domain,
        embedding_function=get_embeddings(),
        persist_directory=str(CHROMA_DIR / domain),
    )
    retriever = HybridRetriever(vectordb, fetch_k=RETRIEVAL_FETCH_K)
    llm = get_llm(AGENT_MODEL)

    def _prepare(question: str) -> tuple[str, list[str], list[dict]]:
        """Hybrid retrieve -> rerank -> gate; returns (prompt, sources, chunks)."""
        candidates = retriever.invoke(question)
        scored = _rerank_and_gate(question, candidates)
        if not scored:
            return NO_CONTEXT_PROMPT.format(description=description), ["general knowledge"], []

        docs = [doc for doc, _ in scored]
        context = "\n\n".join(f"[source: {d.metadata['source']}]\n{d.page_content}" for d in docs)
        prompt = SYSTEM_PROMPT.format(description=description, context=context)
        sources = sorted({d.metadata["source"] for d in docs})
        chunks = [
            {
                "source": doc.metadata["source"],
                "text": doc.page_content,
                **({"score": round(prob, 3)} if prob is not None else {}),
            }
            for doc, prob in scored
        ]
        return prompt, sources, chunks

    def answer(question: str) -> AgentResult:
        prompt, sources, chunks = _prepare(question)
        response = llm.invoke([("system", prompt), ("human", question)])
        return AgentResult(answer=response.content, sources=sources, chunks=chunks)

    def stream(question: str):
        """Streaming variant: yields {"sources": [...], "chunks": [...]} once, then {"delta": str}."""
        prompt, sources, chunks = _prepare(question)
        yield {"sources": sources, "chunks": chunks}
        for chunk in llm.stream([("system", prompt), ("human", question)]):
            if chunk.content:
                yield {"delta": chunk.content}

    answer.stream = stream
    answer.refresh = retriever.refresh  # rebuild BM25 after live uploads
    return answer
