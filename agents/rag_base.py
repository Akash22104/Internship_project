"""Shared retrieval + answer logic used by every vector-backed specialist agent.

Each domain agent module (hr_policy_agent.py, it_helpdesk_agent.py, ...) just calls
`make_rag_agent()` with a domain name and a short description of what it covers — the retrieval,
prompting, and citation logic lives here once.
"""

from dataclasses import dataclass, field

from langchain_chroma import Chroma

from config import AGENT_MODEL, CHROMA_DIR, RETRIEVAL_K, get_embeddings, get_llm

SYSTEM_PROMPT = """You are a specialist assistant for "{description}" at this company.
Answer the employee's question using ONLY the context provided below. If the context doesn't
contain the answer, say you don't have enough information rather than guessing.

Cite which source document each fact comes from using the [source: <filename>] format inline.

Context:
{context}
"""


@dataclass
class AgentResult:
    answer: str
    sources: list[str] = field(default_factory=list)


def make_rag_agent(domain: str, description: str):
    vectordb = Chroma(
        collection_name=domain,
        embedding_function=get_embeddings(),
        persist_directory=str(CHROMA_DIR / domain),
    )
    retriever = vectordb.as_retriever(search_kwargs={"k": RETRIEVAL_K})
    llm = get_llm(AGENT_MODEL)

    def answer(question: str) -> AgentResult:
        docs = retriever.invoke(question)
        if not docs:
            return AgentResult(answer="I couldn't find anything relevant in this domain.", sources=[])

        context = "\n\n".join(f"[source: {d.metadata['source']}]\n{d.page_content}" for d in docs)
        prompt = SYSTEM_PROMPT.format(description=description, context=context)
        response = llm.invoke([("system", prompt), ("human", question)])

        sources = sorted({d.metadata["source"] for d in docs})
        return AgentResult(answer=response.content, sources=sources)

    return answer
