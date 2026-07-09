"""General assistant agent — answers questions that don't match any specialist domain.

No RAG: this agent answers directly from the LLM's general knowledge (definitions, how-tos,
general tech/world questions, small talk). The orchestrator routes here when the classifier
finds no relevant specialist, so the assistant never refuses a reasonable question.
"""

from dataclasses import dataclass, field

from config import AGENT_MODEL, get_llm

SYSTEM_PROMPT = """You are a helpful general-purpose assistant for employees at this company.
The question was not matched to any internal knowledge base (HR policy, IT helpdesk, tech docs,
project knowledge, or people/asset directory), so answer it from your own general knowledge.

Guidelines:
- Answer clearly and concisely.
- If the question actually needs company-specific information you don't have (e.g. internal
  policies, credentials, project details), say so and suggest rephrasing toward one of the
  internal domains — but still give any generally useful information you can.
- Do not invent company-specific facts."""


@dataclass
class AgentResult:
    answer: str
    sources: list[str] = field(default_factory=list)


_llm = get_llm(AGENT_MODEL)


def answer(question: str) -> AgentResult:
    response = _llm.invoke([("system", SYSTEM_PROMPT), ("human", question)])
    return AgentResult(answer=response.content, sources=["general knowledge"])


def stream(question: str):
    """Streaming variant: yields {"sources": [...], "chunks": []} once, then {"delta": str} chunks."""
    yield {"sources": ["general knowledge"], "chunks": []}
    for chunk in _llm.stream([("system", SYSTEM_PROMPT), ("human", question)]):
        if chunk.content:
            yield {"delta": chunk.content}


answer.stream = stream
