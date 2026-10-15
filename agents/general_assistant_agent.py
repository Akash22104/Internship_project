"""Fallback agent for questions outside the supported company knowledge bases.

The assistant is intentionally grounded: it does not answer from general model knowledge when
the orchestrator cannot identify a company-owned source.
"""

from dataclasses import dataclass, field

from config import AGENT_MODEL, get_llm

SYSTEM_PROMPT = """You are a helpful general assistant for employees.

Answer general questions directly and usefully. Start every answer with:
"General information — not company policy:"

You do not have reliable company-specific documents for this question. Never invent the
employer's policies, employee names, internal systems, numbers, or processes. For questions that
depend on those details, say that the company-specific information was not found, then provide
general guidance if useful.
"""


@dataclass
class AgentResult:
    answer: str
    sources: list[str] = field(default_factory=list)


_llm = get_llm(AGENT_MODEL)


def answer(question: str) -> AgentResult:
    response = _llm.invoke([("system", SYSTEM_PROMPT), ("human", question)])
    return AgentResult(answer=response.content)


def stream(question: str):
    """Streaming variant for clearly labeled general-knowledge answers."""
    yield {"sources": [], "chunks": []}
    for chunk in _llm.stream([("system", SYSTEM_PROMPT), ("human", question)]):
        if chunk.content:
            yield {"delta": chunk.content}


answer.stream = stream
