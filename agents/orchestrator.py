"""LangGraph supervisor: resolves the employee's question against recent conversation history,
classifies it, routes it to one or more specialist agents, then synthesizes a single answer with
cited sources.

Run interactively with: `python -m agents.orchestrator` (drops into a multi-turn REPL), or
`python -m agents.orchestrator "How do I reset my VPN password?"` for one-shot mode.
"""

import json
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from config import ORCHESTRATOR_MODEL, get_llm
from agents import (
    general_assistant_agent,
    hr_policy_agent,
    it_helpdesk_agent,
    people_asset_agent,
    project_knowledge_agent,
    tech_docs_agent,
)

AGENT_REGISTRY = {
    "hr_policy": (hr_policy_agent.answer, "HR, leave, travel, reimbursement, and compliance policy"),
    "it_helpdesk": (it_helpdesk_agent.answer, "IT helpdesk: passwords, accounts, software installs, tickets"),
    "tech_docs": (tech_docs_agent.answer, "Technical docs: API docs, coding standards, architecture, deployment/CI-CD"),
    "project_knowledge": (
        project_knowledge_agent.answer,
        "Project knowledge: meeting notes, design docs, action items, known bugs",
    ),
    "people_asset": (
        people_asset_agent.answer,
        "Finding which employee has a specific skill/expertise ('who knows X', 'who can help with Y'), "
        "or laptop/software-license/peripheral tracking",
    ),
    "general_assistant": (
        general_assistant_agent.answer,
        "General questions not covered by any internal knowledge base: definitions, how-tos, "
        "general tech/world knowledge, greetings, small talk",
    ),
}

# Used when the classifier finds no relevant specialist, so no question goes unanswered.
FALLBACK_AGENT = "general_assistant"

_classifier_llm = get_llm(ORCHESTRATOR_MODEL)


HISTORY_TURNS_FOR_CONDENSING = 3


class Turn(TypedDict):
    question: str
    answer: str


class GraphState(TypedDict):
    question: str  # the raw question as typed this turn
    history: list[Turn]  # prior turns in this conversation, oldest first
    standalone_question: str  # `question` rewritten to stand on its own, given `history`
    route: list[str]
    agent_answers: dict[str, dict]
    final_answer: str


def _condense_question(state: GraphState) -> GraphState:
    history = state.get("history") or []
    if not history:
        return {**state, "standalone_question": state["question"]}

    history_text = "\n".join(
        f"Q: {turn['question']}\nA: {turn['answer']}" for turn in history[-HISTORY_TURNS_FOR_CONDENSING:]
    )
    prompt = f"""Given this conversation history and a follow-up question, rewrite the follow-up as a
standalone question that includes any context it implicitly relies on (e.g. "what about after
probation?" following a question about earned leave becomes "What is the earned leave policy after
probation?"). Do NOT answer the question, only rewrite it. If it's already standalone, return it
unchanged. If the follow-up is a greeting, thanks, or other small talk that doesn't reference the
prior conversation (e.g. "hi", "hai", "hello", "thanks"), return it unchanged rather than forcing
it to relate to the history.

Conversation history:
{history_text}

Follow-up question: "{state['question']}"

Respond with ONLY the rewritten standalone question, nothing else."""

    response = _classifier_llm.invoke(prompt)
    standalone = response.content.strip().strip('"')
    return {**state, "standalone_question": standalone or state["question"]}


def _classify(state: GraphState) -> GraphState:
    domain_list = "\n".join(f"- {name}: {desc}" for name, (_, desc) in AGENT_REGISTRY.items())
    prompt = f"""Classify which specialist agent(s) should answer this employee question.
Available agents:
{domain_list}

Examples:
- "Who knows Kubernetes?" -> ["people_asset"] (asking about a person's skill, not documentation)
- "What's our Kubernetes deployment process?" -> ["tech_docs"] (asking about documented process)
- "Do we have a spare laptop?" -> ["people_asset"]

Question: "{state['standalone_question']}"

Respond with ONLY a JSON array of agent names from the list above that are relevant
(e.g. ["hr_policy"] or ["hr_policy", "tech_docs"]). Pick the smallest set that fully answers
the question. Only pick general_assistant when no specialist domain applies. If nothing
matches, respond with []."""

    response = _classifier_llm.invoke(prompt)
    match = re.search(r"\[.*?\]", response.content, re.DOTALL)
    route: list[str] = []
    if match:
        try:
            route = [name for name in json.loads(match.group()) if name in AGENT_REGISTRY]
        except json.JSONDecodeError:
            route = []

    if not route:
        route = [FALLBACK_AGENT]

    return {**state, "route": route}


def _retrieve_and_answer(state: GraphState) -> GraphState:
    agent_answers = {}
    for domain in state["route"]:
        answer_fn, _ = AGENT_REGISTRY[domain]
        result = answer_fn(state["standalone_question"])
        agent_answers[domain] = {
            "answer": result.answer,
            "sources": result.sources,
            "chunks": getattr(result, "chunks", []),
        }
    return {**state, "agent_answers": agent_answers}


def _synthesize(state: GraphState) -> GraphState:
    agent_answers = state["agent_answers"]

    if not agent_answers:
        return {
            **state,
            "final_answer": "I couldn't find a specialist agent to answer that. Could you rephrase, "
            "or is this outside HR/IT/tech docs/project knowledge/people-asset topics?",
        }

    if len(agent_answers) == 1:
        ((domain, result),) = agent_answers.items()
        sources = ", ".join(result["sources"]) or "none"
        return {**state, "final_answer": f"{result['answer']}\n\n_Answered by: {domain} | Sources: {sources}_"}

    response = _classifier_llm.invoke(_merge_prompt(state))
    return {**state, "final_answer": response.content}


def _merge_prompt(state: GraphState) -> str:
    sections = "\n\n".join(
        f"### {domain}\n{result['answer']}\nSources: {', '.join(result['sources'])}"
        for domain, result in state["agent_answers"].items()
    )
    return f"""Merge these specialist answers into one coherent, well-organized response for the
employee's question: "{state['standalone_question']}"

{sections}

Keep each agent's source citations. Use short headings only if it improves clarity."""


def build_graph():
    graph = StateGraph(GraphState)
    graph.add_node("condense_question", _condense_question)
    graph.add_node("classify", _classify)
    graph.add_node("retrieve_and_answer", _retrieve_and_answer)
    graph.add_node("synthesize", _synthesize)

    graph.add_edge(START, "condense_question")
    graph.add_edge("condense_question", "classify")
    graph.add_edge("classify", "retrieve_and_answer")
    graph.add_edge("retrieve_and_answer", "synthesize")
    graph.add_edge("synthesize", END)

    return graph.compile()


_app = build_graph()


def ask(question: str, history: list[Turn] | None = None) -> GraphState:
    return _app.invoke(
        {
            "question": question,
            "history": history or [],
            "standalone_question": "",
            "route": [],
            "agent_answers": {},
            "final_answer": "",
        }
    )


def ask_stream(question: str, history: list[Turn] | None = None):
    """Generator variant of `ask` for streaming UIs.

    Yields dicts: {"type": "routing", "route": [...], "standalone_question": str} once,
    then {"type": "delta", "text": str} per token chunk,
    then {"type": "done", "final_answer": str} last.

    Single-agent questions stream the specialist's answer token-by-token; multi-agent
    questions run the specialists to completion, then stream the merge step.
    """
    state: GraphState = {
        "question": question,
        "history": history or [],
        "standalone_question": "",
        "route": [],
        "agent_answers": {},
        "final_answer": "",
    }
    state = _condense_question(state)
    state = _classify(state)
    yield {"type": "routing", "route": state["route"], "standalone_question": state["standalone_question"]}

    parts: list[str] = []
    retrieved_chunks: list[dict] = []
    if len(state["route"]) == 1:
        domain = state["route"][0]
        answer_fn, _ = AGENT_REGISTRY[domain]
        sources: list[str] = []
        for event in answer_fn.stream(state["standalone_question"]):
            if "sources" in event:
                sources = event["sources"]
                retrieved_chunks = [{"domain": domain, **c} for c in event.get("chunks", [])]
            elif "delta" in event:
                parts.append(event["delta"])
                yield {"type": "delta", "text": event["delta"]}
        tail = f"\n\n_Answered by: {domain} | Sources: {', '.join(sources) or 'none'}_"
        parts.append(tail)
        yield {"type": "delta", "text": tail}
    else:
        state = _retrieve_and_answer(state)
        retrieved_chunks = [
            {"domain": domain, **c}
            for domain, result in state["agent_answers"].items()
            for c in result.get("chunks", [])
        ]
        for chunk in _classifier_llm.stream(_merge_prompt(state)):
            if chunk.content:
                parts.append(chunk.content)
                yield {"type": "delta", "text": chunk.content}

    yield {"type": "chunks", "chunks": retrieved_chunks}
    yield {"type": "done", "final_answer": "".join(parts)}


def _repl() -> None:
    print("Multi-turn REPL — type a question, or 'exit' to quit.\n")
    history: list[Turn] = []
    while True:
        question = input("You: ").strip()
        if question.lower() in {"exit", "quit"}:
            break
        result = ask(question, history=history)
        if result["standalone_question"] != question:
            print(f"(resolved to: {result['standalone_question']})")
        print(f"Routed to: {result['route']}")
        print(f"Assistant: {result['final_answer']}\n")
        history.append({"question": question, "answer": result["final_answer"]})


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        result = ask(" ".join(sys.argv[1:]))
        print(f"Routed to: {result['route']}\n")
        print(result["final_answer"])
    else:
        _repl()
