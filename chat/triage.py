"""Explainable, failure-tolerant IT ticket triage."""

import json

from config import GROQ_API_KEY, ORCHESTRATOR_MODEL, get_llm


def _fallback_triage(summary: str) -> dict:
    text = summary.lower()
    rules = [
        ("network", ("vpn", "wifi", "wi-fi", "network", "internet", "connection")),
        ("account", ("password", "login", "sign in", "account", "locked", "access")),
        ("hardware", ("laptop", "monitor", "keyboard", "mouse", "screen", "printer", "headset")),
        ("software", ("install", "application", "software", "crash", "error", "license")),
    ]
    category = next((name for name, words in rules if any(word in text for word in words)), "other")
    priority = "high" if any(word in text for word in ("urgent", "blocked", "outage", "everyone", "security")) else "normal"
    return {
        "category": category,
        "recommended_priority": priority,
        "confidence": 0.35 if category != "other" else 0.15,
        "reason": "Keyword-based fallback triage; please review.",
        "details": {"affected_service": "", "symptoms": summary[:500], "impact": ""},
        "suggested_resolution": "",
    }


def triage_ticket(summary: str) -> dict:
    """Return a constrained classification and a source-grounded runbook suggestion.

    The deterministic fallback keeps ticket creation available when the LLM provider is down.
    A knowledge-based recommendation is only included when the IT agent retrieved a source.
    """
    result = _fallback_triage(summary)
    if GROQ_API_KEY:
        prompt = (
            "Classify this IT support ticket. Return only JSON with keys category, priority, "
            "confidence, reason, details. details must have affected_service, symptoms, impact "
            "(short strings; do not invent missing information). category must be one of account, network, hardware, software, other. "
            "priority must be one of low, normal, high, urgent. confidence must be 0 to 1. "
            "Do not infer business impact absent from the request.\nTicket: " + summary[:2000]
        )
        try:
            response = get_llm(ORCHESTRATOR_MODEL).invoke(prompt)
            parsed = json.loads(response.content)
            category = parsed.get("category")
            priority = parsed.get("priority")
            confidence = float(parsed.get("confidence", 0))
            reason = str(parsed.get("reason", ""))[:500]
            details = parsed.get("details", {})
            if category in {"account", "network", "hardware", "software", "other"} and priority in {
                "low", "normal", "high", "urgent"
            } and 0 <= confidence <= 1:
                result.update(
                    category=category,
                    recommended_priority=priority,
                    confidence=confidence,
                    reason=reason or "Classified by the ticket triage model.",
                    details={
                        key: str(details.get(key, ""))[:500]
                        for key in ("affected_service", "symptoms", "impact")
                    } if isinstance(details, dict) else result["details"],
                )
        except Exception:
            pass

    # Runbook advice must be grounded in a retrieved IT document, never generated as a free-form guess.
    if GROQ_API_KEY:
        try:
            from agents import it_helpdesk_agent

            answer = it_helpdesk_agent.answer(summary)
            if answer.sources:
                result["suggested_resolution"] = answer.answer[:4000]
        except Exception:
            pass
    return result
