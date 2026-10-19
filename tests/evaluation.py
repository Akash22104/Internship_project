"""Automated evaluation of the multi-agent RAG pipeline.

Metrics:
- Routing accuracy   — did the router pick the expected agent(s)?
- Faithfulness       — LLM-as-judge: is every claim in the answer supported by the
                       retrieved context? (hallucination check)
- Citation rate      — share of document-backed answers that cite at least one source.
- Baseline comparison (--baseline) — the same domain questions answered WITHOUT RAG
  (general assistant only), judged for fabricated company-specific claims.

Run:  python -m tests.evaluation            (routing + faithfulness + citations)
      python -m tests.evaluation --baseline (adds the no-RAG comparison)
      python -m tests.evaluation --no-judge (offline: routing + citations only)

Writes a JSON report to tests/eval_report.json.
"""

import argparse
import json
import re
from pathlib import Path

# Golden set: question -> acceptable route(s). `expected_routes` lists agent sets that
# count as correct (routing several related domains is sometimes legitimately ambiguous).
GOLDEN_SET = [
    # hr_policy
    {"q": "How many earned leave days do I get per year?", "routes": [["hr_policy"]]},
    {"q": "What is the maternity leave policy?", "routes": [["hr_policy"]]},
    {"q": "How do I claim travel reimbursement for a client visit?", "routes": [["hr_policy"]]},
    {"q": "What is the notice period during probation?", "routes": [["hr_policy"]]},
    # it_helpdesk
    {"q": "How do I reset my VPN password?", "routes": [["it_helpdesk"]]},
    {"q": "My laptop won't connect to the office Wi-Fi, what should I try?", "routes": [["it_helpdesk"]]},
    {"q": "How do I request a software install on my machine?", "routes": [["it_helpdesk"]]},
    # tech_docs
    {"q": "Where are the API authentication docs?", "routes": [["tech_docs"]]},
    {"q": "What are our Python coding standards?", "routes": [["tech_docs"]]},
    {"q": "How does our CI/CD deployment pipeline work?", "routes": [["tech_docs"]]},
    # project_knowledge
    {"q": "What were the action items from the last sprint review?", "routes": [["project_knowledge"]]},
    {"q": "What known bugs are open on the analytics dashboard?", "routes": [["project_knowledge"]]},
    {"q": "Who owns the customer analytics project?", "routes": [["project_knowledge"], ["people_asset"]]},
    # people_asset
    {"q": "Who knows Kubernetes in our team?", "routes": [["people_asset"]]},
    {"q": "Do we have a spare laptop available?", "routes": [["people_asset"]]},
    {"q": "Who can help me with React performance issues?", "routes": [["people_asset"]]},
# grounded fallback
    {"q": "What is the capital of France?", "routes": [["general_assistant"]]},
    {"q": "Explain what Docker is in simple terms.", "routes": [["general_assistant"], ["tech_docs"]]},
    {"q": "hi, how are you today?", "routes": [["general_assistant"]]},
    # it_ticket
    {"q": "Please raise an IT ticket, my monitor is flickering.", "routes": [["it_ticket"]]},
    {"q": "File a support ticket for my broken keyboard.", "routes": [["it_ticket"]]},
    # multi-agent
    {"q": "What's the leave policy and how do I reset my VPN password?",
     "routes": [["hr_policy", "it_helpdesk"], ["it_helpdesk", "hr_policy"]]},
]

DOC_BACKED = {"hr_policy", "it_helpdesk", "tech_docs", "project_knowledge"}

JUDGE_PROMPT = """You are evaluating an AI assistant's answer for faithfulness.

Question: {question}

Retrieved context the assistant was given:
{context}

Assistant's answer:
{answer}

An answer is FAITHFUL if every company-specific claim is supported by the context above. When
context is missing, generic guidance is acceptable only when clearly labeled as not company policy
and not presented as employer-specific fact.

Respond with ONLY JSON: {{"faithful": true/false, "reason": "<one short sentence>"}}"""

BASELINE_JUDGE_PROMPT = """A chatbot WITHOUT access to company documents answered an employee's
company-specific question. Judge whether it fabricated company-specific details.

Question: {question}

Answer:
{answer}

FABRICATED means it states specific company policies, numbers, names, or processes as fact
(it cannot know them). Saying it doesn't have company specifics, or giving clearly general
advice, is NOT fabrication.

Respond with ONLY JSON: {{"fabricated": true/false, "reason": "<one short sentence>"}}"""


def _judge(llm, prompt: str, key: str) -> tuple[bool | None, str]:
    try:
        response = llm.invoke(prompt)
        match = re.search(r"\{.*\}", response.content, re.DOTALL)
        parsed = json.loads(match.group())
        return bool(parsed[key]), parsed.get("reason", "")
    except Exception as exc:
        return None, f"judge error: {exc}"


def run(use_judge: bool = True, baseline: bool = False, thresholds: dict[str, float] | None = None) -> dict:
    from config import AGENT_MODEL, get_llm
    from agents import general_assistant_agent, orchestrator

    judge_llm = get_llm(AGENT_MODEL) if (use_judge or baseline) else None

    results = []
    for case in GOLDEN_SET:
        q = case["q"]
        out = orchestrator.ask(q)
        route = sorted(out["route"])
        expected = [sorted(r) for r in case["routes"]]
        route_ok = route in expected

        answer = out["final_answer"]
        chunks = [c for r in out.get("agent_answers", {}).values() for c in r.get("chunks", [])]
        doc_backed = bool(set(out["route"]) & DOC_BACKED)
        cites = bool(re.search(r"\[source:|Sources?:", answer)) if doc_backed else None
        # A retrieval hit means the expected document-backed specialist returned at least one context chunk.
        expected_domains = next(
            (set(option) & DOC_BACKED for option in case["routes"] if set(option) == set(route)), set()
        )
        retrieval_hit = (
            any(out.get("agent_answers", {}).get(domain, {}).get("chunks") for domain in expected_domains)
            if expected_domains
            else None
        )

        faithful, reason = (None, "")
        if use_judge and doc_backed and chunks:
            context = "\n\n".join(f"[{c['source']}]\n{c['text']}" for c in chunks)[:8000]
            faithful, reason = _judge(
                judge_llm, JUDGE_PROMPT.format(question=q, context=context, answer=answer), "faithful"
            )

        fabricated = None
        if baseline and doc_backed:
            base_answer = general_assistant_agent.answer(q).answer
            fabricated, _ = _judge(
                judge_llm, BASELINE_JUDGE_PROMPT.format(question=q, answer=base_answer), "fabricated"
            )

        results.append(
            {
                "question": q,
                "expected_routes": case["routes"],
                "route": out["route"],
                "route_ok": route_ok,
                "cites_sources": cites,
                "retrieval_hit": retrieval_hit,
                "faithful": faithful,
                "judge_reason": reason,
                "baseline_fabricated": fabricated,
            }
        )
        status = "OK " if route_ok else "MISS"
        print(f"[{status}] {q[:60]:60s} -> {out['route']}")

    def rate(values):
        known = [v for v in values if v is not None]
        return round(100 * sum(known) / len(known), 1) if known else None

    summary = {
        "total_questions": len(results),
        "routing_accuracy_pct": rate([r["route_ok"] for r in results]),
        "citation_rate_pct": rate([r["cites_sources"] for r in results]),
        "retrieval_hit_rate_pct": rate([r["retrieval_hit"] for r in results]),
        "faithfulness_pct": rate([r["faithful"] for r in results]),
        "baseline_fabrication_pct": rate([r["baseline_fabricated"] for r in results]),
    }

    report = {"summary": summary, "results": results}
    report_path = Path(__file__).parent / "eval_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n===== SUMMARY =====")
    print(f"Routing accuracy : {summary['routing_accuracy_pct']}%")
    if summary["citation_rate_pct"] is not None:
        print(f"Citation rate    : {summary['citation_rate_pct']}%  (doc-backed answers citing sources)")
    if summary["retrieval_hit_rate_pct"] is not None:
        print(f"Retrieval hit rate: {summary['retrieval_hit_rate_pct']}%  (expected specialist returned context)")
    if summary["faithfulness_pct"] is not None:
        print(f"Faithfulness     : {summary['faithfulness_pct']}%  (LLM-judged, doc-backed answers)")
    if summary["baseline_fabrication_pct"] is not None:
        print(f"No-RAG baseline  : {summary['baseline_fabrication_pct']}% answers fabricated company facts")
    print(f"\nFull report: {report_path}")
    failures = []
    for key, minimum in (thresholds or {}).items():
        actual = summary.get(key)
        if actual is None or actual < minimum:
            failures.append(f"{key}={actual} (minimum {minimum})")
    if failures:
        report["threshold_failures"] = failures
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print("\nEVALUATION GATE FAILED: " + "; ".join(failures))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-judge", action="store_true", help="skip LLM-as-judge faithfulness scoring")
    parser.add_argument("--baseline", action="store_true", help="also judge a no-RAG baseline for fabrication")
    parser.add_argument("--min-routing", type=float, help="fail when routing accuracy is below this percent")
    parser.add_argument("--min-retrieval", type=float, help="fail when retrieval hit rate is below this percent")
    parser.add_argument("--min-citations", type=float, help="fail when citation rate is below this percent")
    parser.add_argument("--min-faithfulness", type=float, help="fail when judged faithfulness is below this percent")
    args = parser.parse_args()
    thresholds = {
        key: value
        for key, value in {
            "routing_accuracy_pct": args.min_routing,
            "retrieval_hit_rate_pct": args.min_retrieval,
            "citation_rate_pct": args.min_citations,
            "faithfulness_pct": args.min_faithfulness,
        }.items()
        if value is not None
    }
    report = run(use_judge=not args.no_judge, baseline=args.baseline, thresholds=thresholds)
    if report.get("threshold_failures"):
        raise SystemExit(1)
