"""Tolerant parsing of structured LLM replies.

Chat models asked for "only JSON" still often wrap it in ```json fences or add a sentence
before or after it. These helpers recover the object without importing any model or vector
store, so they are cheap to unit-test.
"""

import json
import re

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_DECODER = json.JSONDecoder()


def extract_json_object(text) -> dict | None:
    """Return the first JSON object in ``text``, or None if there is none.

    Tries, in order: the whole reply, the contents of each fenced code block, then the
    first decodable object starting at any "{" in the reply.
    """
    if not isinstance(text, str):
        return None

    candidates = [text.strip(), *(block.strip() for block in _FENCE.findall(text))]
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed

    for start in (i for i, ch in enumerate(text) if ch == "{"):
        try:
            parsed, _ = _DECODER.raw_decode(text, start)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def parse_route_decision(
    reply, question: str, valid_agents, fallback_agent: str, exclusive_agent: str | None = None
) -> tuple[str, list[str]]:
    """Turn the router's reply into ``(standalone_question, route)``.

    Unknown or malformed agent names are dropped; an empty route becomes ``[fallback_agent]``;
    ``exclusive_agent`` (ticket creation) is never combined with other agents.
    """
    parsed = extract_json_object(reply) or {}

    standalone = parsed.get("question")
    standalone = standalone.strip().strip('"') if isinstance(standalone, str) else ""
    standalone = standalone or question

    agents = parsed.get("agents")
    if isinstance(agents, str):
        agents = [agents]
    if not isinstance(agents, list):
        agents = []
    route: list[str] = []
    for name in agents:
        if isinstance(name, str) and name in valid_agents and name not in route:
            route.append(name)

    if not route:
        route = [fallback_agent]
    if exclusive_agent and exclusive_agent in route:
        route = [exclusive_agent]
    return standalone, route
