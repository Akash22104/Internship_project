"""People/Asset agent — expert finder + asset tracking.

Unlike the other specialists, this isn't free-text RAG: the dataset (employees.json, assets.json)
is small and structured, so the whole thing is passed to the LLM as context rather than chunked and
embedded into a vector store. Swap in a real HRIS/ITAM API call here once one is available.
"""

import json
from dataclasses import dataclass, field

from config import AGENT_MODEL, ASSETS_PATH, EMPLOYEES_PATH, get_llm

SYSTEM_PROMPT = """You are a specialist assistant for finding internal experts and tracking assets
(laptops, software licenses, peripherals) at this company.

Answer the employee's question using the employee directory and asset inventory data below.
If the data doesn't contain the answer, say that the company-specific information was not found
and provide general guidance only when useful. Clearly label it "General information — not
company policy:". Never invent employees, assets, or other company-specific facts not in the data.

Employee directory:
{employees}

Asset inventory:
{assets}
"""


@dataclass
class AgentResult:
    answer: str
    sources: list[str] = field(default_factory=list)


def _make_answer_fn():
    employees = json.loads(EMPLOYEES_PATH.read_text(encoding="utf-8"))
    assets = json.loads(ASSETS_PATH.read_text(encoding="utf-8"))
    llm = get_llm(AGENT_MODEL)

    prompt = SYSTEM_PROMPT.format(
        employees=json.dumps(employees, indent=2),
        assets=json.dumps(assets, indent=2),
    )

    def answer(question: str) -> AgentResult:
        response = llm.invoke([("system", prompt), ("human", question)])
        return AgentResult(answer=response.content, sources=["employees.json", "assets.json"])

    def stream(question: str):
        """Streaming variant: yields {"sources": [...], "chunks": []} once, then {"delta": str} chunks."""
        yield {"sources": ["employees.json", "assets.json"], "chunks": []}
        for chunk in llm.stream([("system", prompt), ("human", question)]):
            if chunk.content:
                yield {"delta": chunk.content}

    answer.stream = stream
    return answer


answer = _make_answer_fn()
