"""Shared retrieval + answer logic used by every vector-backed specialist agent.

Each domain agent module (hr_policy_agent.py, it_helpdesk_agent.py, ...) just calls
`make_rag_agent()` with a domain name and a short description of what it covers — the retrieval,
prompting, and citation logic lives here once.
"""

from dataclasses import dataclass, field

from langchain_chroma import Chroma

from config import AGENT_MODEL, CHROMA_DIR, RETRIEVAL_K, get_embeddings, get_llm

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

No relevant company documents were found for this question. Answer it from your own general
knowledge, and note that the answer is general knowledge rather than company policy/documentation.
Never invent company-specific facts (policies, names, numbers, URLs)."""


@dataclass
class AgentResult:
    answer: str
    sources: list[str] = field(default_factory=list)
    chunks: list[dict] = field(default_factory=list)  # [{"source", "text"}, ...] — the retrieved context


def make_rag_agent(domain: str, description: str):
    vectordb = Chroma(
        collection_name=domain,
        embedding_function=get_embeddings(),
        persist_directory=str(CHROMA_DIR / domain),
    )
    retriever = vectordb.as_retriever(search_kwargs={"k": RETRIEVAL_K})
    llm = get_llm(AGENT_MODEL)

    def _prepare(question: str) -> tuple[str, list[str], list[dict]]:
        """Retrieve context and build the system prompt; returns (prompt, sources, chunks)."""
        docs = retriever.invoke(question)
        if not docs:
            return NO_CONTEXT_PROMPT.format(description=description), ["general knowledge"], []

        context = "\n\n".join(f"[source: {d.metadata['source']}]\n{d.page_content}" for d in docs)
        prompt = SYSTEM_PROMPT.format(description=description, context=context)
        sources = sorted({d.metadata["source"] for d in docs})
        chunks = [{"source": d.metadata["source"], "text": d.page_content} for d in docs]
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
    return answer
