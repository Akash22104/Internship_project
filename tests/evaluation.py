"""Automated evaluation of the multi-agent RAG pipeline over the labelled set in tests.golden_set.

Metrics:
- Routing accuracy    — did the router pick an acceptable agent set? (plus a confusion matrix)
- Source recall@k/MRR — did the expected specialist retrieve the labelled source file(s), and at
                        what rank among the context units handed to the LLM?
- Retrieval hit rate  — share of answerable document-backed cases where every labelled source
                        was retrieved (stricter than "some chunk came back").
- Fact accuracy       — share of answers containing every labelled key fact (string match).
- Abstention rate     — for questions no company document answers, share of answers that say so
                        or label general information instead of inventing a policy.
- Faithfulness        — LLM-as-judge: is every claim in the answer supported by the retrieved
                        context? (hallucination check)
- Citation rate       — share of document-backed answers that cite at least one source.
- Latency and tokens  — p50/p95 end-to-end seconds and LLM token usage per question.
- Baseline comparison (--baseline) — the same domain questions answered WITHOUT RAG
  (general assistant only), judged for fabricated company-specific claims and fact accuracy.

Each result also gets a `failure_type` (routing, retrieval, generation, unfaithful,
hallucinated_policy) for error analysis.

Run:  python -m tests.evaluation            (all metrics except the baseline)
      python -m tests.evaluation --baseline (adds the no-RAG comparison)
      python -m tests.evaluation --no-judge (skips the faithfulness judge; still calls the agents)
      python -m tests.evaluation --resume   (continue after a quota/rate-limit stop)
      python -m tests.evaluation --retrieval-only  (router + retrieval only; no answer-model calls)

Writes a JSON report to tests/eval_report.json.
"""

import argparse
import json
import re
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path

from tests.golden_set import GOLDEN_SET

DOC_BACKED = {"hr_policy", "it_helpdesk", "tech_docs", "project_knowledge"}
REPORT_PATH = Path(__file__).parent / "eval_report.json"


def progress_path(report_path: Path) -> Path:
    return report_path.with_name(report_path.stem + "_progress.jsonl")

# Phrases the agents use when company documents don't answer the question.
# Matched against normalize()d answers (lowercase, any dash -> space, straight apostrophes).
ABSTAIN_RE = re.compile(
    r"not (?:a )?company (?:specific )?polic(?:y|ies)|not found|was found|were found"
    r"|(?:could not|couldn't|can't|cannot|unable to|was not able to|wasn't able to|not able to) (?:find|locate)"
    r"|no (?:relevant |specific )?(?:company specific |company )?(?:information|policy|policies|document|details|record)"
    r"|(?:doesn't|does not|don't|do not|didn't|did not) (?:cover|mention|specify|contain|include|have|list|say)"
    r"|(?:isn't|is not|aren't|are not) (?:covered|mentioned|specified|included|available|listed)"
    r"|not (?:mentioned|specified|covered|available|documented|listed)"
)


def abstains(answer: str) -> bool:
    return bool(ABSTAIN_RE.search(normalize(answer).replace("\u2019", "'")))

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


NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "fifteen": "15",
    "eighteen": "18", "thirty": "30", "forty five": "45", "sixty": "60", "ninety": "90",
}


def normalize(text: str) -> str:
    """Lowercase and flatten formatting so key facts match however the model writes them."""
    text = text.lower()
    text = re.sub(r"[   ]", " ", text)
    text = re.sub(r"[*`]", "", text)  # drop markdown emphasis; underscores stay for identifiers
    text = re.sub(r"(?<=\d),(?=\d)", "", text)  # 40,000 / 1,00,000 -> 40000 / 100000
    text = re.sub(r"(?<=\d)\s+%", "%", text)  # "10 %" (often a thin space) -> "10%"
    text = re.sub(r"[-‐‑‒–—]", " ", text)
    text = text.replace("₹", " ").replace("inr ", " ")
    text = re.sub(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", lambda m: NUMBER_WORDS[m.group(1)], text)
    return re.sub(r"\s+", " ", text)


def rescore(result: dict, case: dict) -> dict:
    """Recompute answer-based metrics from a saved answer, so matcher fixes apply on --resume."""
    if result.get("answer"):
        if case["facts"]:
            hits = [fact_hit(f, result["answer"]) for f in case["facts"]]
            result["fact_recall"], result["answer_correct"] = sum(hits) / len(hits), all(hits)
        if not case["answerable"]:
            result["abstained"] = abstains(result["answer"])
    result["failure_type"] = _failure_type(result)
    return result


def fact_hit(fact: str, text: str) -> bool:
    normalized = normalize(text)
    return any(normalize(option).strip() in normalized for option in fact.split("|"))


def source_ranks(required: list, chunk_lists: list[list[dict]]) -> list[int | None]:
    """1-based rank of each required source (or its alternatives) in the best agent's context."""
    ranks = []
    for entry in required:
        options = set(entry) if isinstance(entry, list) else {entry}
        best = None
        for chunks in chunk_lists:
            for rank, chunk in enumerate(chunks, start=1):
                if chunk.get("source") in options:
                    best = rank if best is None else min(best, rank)
                    break
        ranks.append(best)
    return ranks


def retrieval_scores(ranks: list[int | None]) -> dict:
    return {
        "source_recall": sum(r is not None for r in ranks) / len(ranks),
        "all_sources_hit": all(r is not None for r in ranks),
        "mrr": sum(1 / r for r in ranks if r) / len(ranks),
        "hit_at_1": all(r == 1 for r in ranks),
    }


class DailyQuotaExceeded(Exception):
    """The provider's per-day token quota is used up; retrying within minutes cannot help."""


class TokenBudgetReached(Exception):
    """This run used its --token-budget; stopping leaves daily quota for the chat app."""


def with_retry(fn, *args, attempts: int = 6, **kwargs):
    """Call fn, backing off on provider rate limits (Groq's free tier allows few requests/minute)."""
    delay = 10.0
    for attempt in range(attempts):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            if "per day" in str(exc).lower():
                raise DailyQuotaExceeded(str(exc)) from exc
            message = str(exc).lower()
            transient = any(marker in message for marker in ("rate", "429", "timeout", "timed out", "connection"))
            if not transient or attempt == attempts - 1:
                raise
            print(f"  transient provider error ({type(exc).__name__}), retrying in {delay:.0f}s")
            time.sleep(delay)
            delay = min(delay * 2, 120)


def _judge(llm, prompt: str, key: str) -> tuple[bool | None, str]:
    try:
        response = with_retry(llm.invoke, prompt)
        match = re.search(r"\{.*\}", response.content, re.DOTALL)
        parsed = json.loads(match.group())
        return bool(parsed[key]), parsed.get("reason", "")
    except DailyQuotaExceeded:
        raise
    except Exception as exc:
        return None, f"judge error: {exc}"


def _failure_type(r: dict) -> str | None:
    if not r["route_ok"]:
        return "routing"
    if r["answerable"] is False:
        return None if r["abstained"] in (True, None) else "hallucinated_policy"
    if r["all_sources_hit"] is False:
        return "retrieval"
    if r["answer_correct"] is False:
        return "generation"
    if r["faithful"] is False:
        return "unfaithful"
    return None


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1)))
    return round(ordered[index], 2)


def rate(values) -> float | None:
    known = [v for v in values if v is not None]
    return round(100 * sum(known) / len(known), 1) if known else None


def mean(values) -> float | None:
    known = [v for v in values if v is not None]
    return round(statistics.mean(known), 3) if known else None


def summarize(results: list[dict]) -> dict:
    latencies = [r["latency_s"] for r in results if r["latency_s"] is not None]
    tokens = [r["total_tokens"] for r in results if r["total_tokens"]]
    answerable = [r for r in results if r["answerable"]]
    return {
        "total_questions": len(results),
        "routing_accuracy_pct": rate([r["route_ok"] for r in results]),
        "retrieval_hit_rate_pct": rate([r["all_sources_hit"] for r in answerable]),
        "source_recall_pct": rate([r["source_recall"] for r in answerable]),
        "hit_at_1_pct": rate([r["hit_at_1"] for r in answerable]),
        "mrr": mean([r["mrr"] for r in answerable]),
        "fact_accuracy_pct": rate([r["answer_correct"] for r in answerable]),
        "fact_recall_pct": rate([r["fact_recall"] for r in answerable]),
        "abstention_pct": rate([r["abstained"] for r in results if r["answerable"] is False]),
        "citation_rate_pct": rate([r["cites_sources"] for r in results]),
        "faithfulness_pct": rate([r["faithful"] for r in results]),
        "baseline_fabrication_pct": rate([r["baseline_fabricated"] for r in results]),
        "baseline_fact_accuracy_pct": rate([r["baseline_answer_correct"] for r in results]),
        "latency_p50_s": _percentile(latencies, 50),
        "latency_p95_s": _percentile(latencies, 95),
        "latency_mean_s": round(statistics.mean(latencies), 2) if latencies else None,
        "tokens_mean": round(statistics.mean(tokens)) if tokens else None,
        "tokens_total": sum(tokens) if tokens else None,
    }


def _route_and_retrieve(orchestrator, question: str, history: list) -> dict:
    """The production router and retrieval, without answer generation (no answer-model calls)."""
    state = orchestrator._route({"question": question, "history": history, "standalone_question": "",
                                 "route": [], "agent_answers": {}, "final_answer": ""})
    agent_answers = {}
    for domain in state["route"]:
        retrieve = getattr(orchestrator.AGENT_REGISTRY[domain][0], "retrieve", None)
        if retrieve:
            agent_answers[domain] = {"answer": "", "sources": [], "chunks": retrieve(state["standalone_question"])}
    return {**state, "agent_answers": agent_answers, "final_answer": ""}


def run(use_judge: bool = True, baseline: bool = False, thresholds: dict[str, float] | None = None,
        pause: float = 0.0, resume: bool = False, retrieval_only: bool = False,
        report_path: Path = REPORT_PATH, token_budget: int | None = None) -> dict:
    from langchain_core.callbacks import get_usage_metadata_callback

    from config import AGENT_MODEL, get_llm
    from agents import general_assistant_agent, orchestrator

    judge_llm = get_llm(AGENT_MODEL) if (use_judge or baseline) else None

    # Each finished question is appended here, so a provider quota error loses nothing:
    # rerun with --resume to continue from the last saved question.
    progress = progress_path(report_path)
    progress.parent.mkdir(parents=True, exist_ok=True)
    if retrieval_only:
        use_judge = baseline = False
    if not resume:
        progress.unlink(missing_ok=True)
    saved = {}
    if progress.exists():
        for line in progress.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            saved[row["question"]] = row
        print(f"Resuming: {len(saved)} questions already evaluated")

    # Tokens this run spent on the answer model (answers, judge, baseline), for --token-budget.
    answer_model_tokens = 0

    def count(usage) -> None:
        nonlocal answer_model_tokens
        answer_model_tokens += sum(
            u.get("total_tokens", 0) for model, u in usage.usage_metadata.items() if AGENT_MODEL in model
        )

    results = []
    for index, case in enumerate(GOLDEN_SET, start=1):
        q = case["q"]
        if q in saved:
            results.append(rescore(saved[q], case))
            continue
        with get_usage_metadata_callback() as usage:
            started = time.perf_counter()
            if retrieval_only:
                out = with_retry(_route_and_retrieve, orchestrator, q, case["history"])
            else:
                out = with_retry(orchestrator.ask, q, case["history"])
            latency = time.perf_counter() - started
        total_tokens = sum(u.get("total_tokens", 0) for u in usage.usage_metadata.values()) or None
        count(usage)

        route = sorted(out["route"])
        route_ok = route in [sorted(r) for r in case["routes"]]
        answer = out["final_answer"]
        agent_answers = out.get("agent_answers", {})
        chunks = [c for r in agent_answers.values() for c in r.get("chunks", [])]
        doc_backed = bool(set(out["route"]) & DOC_BACKED)
        cites = bool(re.search(r"\[source:|Sources?:", answer)) if doc_backed and not retrieval_only else None

        retrieval = {"source_recall": None, "all_sources_hit": None, "mrr": None, "hit_at_1": None}
        ranks = None
        if case["sources"]:
            chunk_lists = [agent_answers[d].get("chunks", []) for d in out["route"] if d in DOC_BACKED]
            ranks = source_ranks(case["sources"], chunk_lists)
            retrieval = retrieval_scores(ranks)

        fact_recall = answer_correct = None
        if case["facts"] and not retrieval_only:
            hits = [fact_hit(f, answer) for f in case["facts"]]
            fact_recall, answer_correct = sum(hits) / len(hits), all(hits)

        abstained = abstains(answer) if not case["answerable"] and not retrieval_only else None

        faithful, reason = (None, "")
        fabricated = baseline_correct = None
        context = "\n\n".join(f"[{c['source']}]\n{c['text']}" for c in chunks)[:8000]
        with get_usage_metadata_callback() as judge_usage:
            if use_judge and doc_backed and chunks:
                faithful, reason = _judge(
                    judge_llm, JUDGE_PROMPT.format(question=q, context=context, answer=answer), "faithful"
                )

            if baseline and case["answerable"] and set(case["routes"][0]) & DOC_BACKED:
                standalone = out.get("standalone_question") or q
                base_answer = with_retry(general_assistant_agent.answer, standalone).answer
                fabricated, _ = _judge(
                    judge_llm, BASELINE_JUDGE_PROMPT.format(question=standalone, answer=base_answer), "fabricated"
                )
                if case["facts"]:
                    baseline_correct = all(fact_hit(f, base_answer) for f in case["facts"])
        count(judge_usage)

        result = {
            "question": q,
            "category": case["category"],
            "answerable": case["answerable"],
            "expected_routes": case["routes"],
            "route": out["route"],
            "route_ok": route_ok,
            "standalone_question": out.get("standalone_question"),
            "expected_sources": case["sources"],
            "retrieved_sources": [[c["source"] for c in agent_answers[d].get("chunks", [])] for d in out["route"]
                                  if d in DOC_BACKED],
            "source_ranks": ranks,
            **retrieval,
            "facts": case["facts"],
            "fact_recall": fact_recall,
            "answer_correct": answer_correct,
            "abstained": abstained,
            "cites_sources": cites,
            "faithful": faithful,
            "judge_reason": reason,
            "baseline_fabricated": fabricated,
            "baseline_answer_correct": baseline_correct,
            "latency_s": round(latency, 2),
            "total_tokens": total_tokens,
            "answer": answer,
            "context": context,
        }
        result["failure_type"] = _failure_type(result)
        results.append(result)
        with progress.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")

        status = "OK  " if result["failure_type"] is None else result["failure_type"][:4].upper()
        print(f"[{index:3d}/{len(GOLDEN_SET)}] [{status}] {q[:58]:58s} -> {out['route']} ({latency:.1f}s)")
        if token_budget and answer_model_tokens >= token_budget:
            raise TokenBudgetReached(f"{answer_model_tokens} {AGENT_MODEL} tokens used (budget {token_budget})")
        if pause:
            time.sleep(pause)

    by_category = defaultdict(list)
    for r in results:
        by_category[r["category"]].append(r)

    confusion = Counter(
        ("+".join(sorted(r["expected_routes"][0])), "+".join(sorted(r["route"])))
        for r in results
    )

    report = {
        "summary": summarize(results),
        "by_category": {name: summarize(rows) for name, rows in sorted(by_category.items())},
        "failure_counts": dict(Counter(r["failure_type"] for r in results if r["failure_type"])),
        "routing_confusion": [
            {"expected": expected, "predicted": predicted, "count": count}
            for (expected, predicted), count in sorted(confusion.items())
        ],
        "results": results,
    }
    report["mode"] = "retrieval_only" if retrieval_only else "full"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    summary = report["summary"]
    labels = [
        ("routing_accuracy_pct", "Routing accuracy", "%"),
        ("retrieval_hit_rate_pct", "Retrieval hit rate", "%  (all labelled sources retrieved)"),
        ("hit_at_1_pct", "Source hit@1", "%"),
        ("mrr", "Source MRR", ""),
        ("fact_accuracy_pct", "Fact accuracy", "%  (answer contains every key fact)"),
        ("abstention_pct", "Abstention", "%  (unanswerable questions answered honestly)"),
        ("citation_rate_pct", "Citation rate", "%"),
        ("faithfulness_pct", "Faithfulness", "%  (LLM-judged)"),
        ("baseline_fabrication_pct", "No-RAG fabrication", "%"),
        ("baseline_fact_accuracy_pct", "No-RAG fact accuracy", "%"),
        ("latency_p50_s", "Latency p50", " s"),
        ("latency_p95_s", "Latency p95", " s"),
        ("tokens_mean", "Tokens / question", ""),
    ]
    print("\n===== SUMMARY =====")
    for key, label, unit in labels:
        if summary[key] is not None:
            print(f"{label:22s}: {summary[key]}{unit}")
    print(f"Failures by type      : {report['failure_counts']}")
    print(f"\nFull report: {report_path}")

    failures = []
    for key, minimum in (thresholds or {}).items():
        actual = summary.get(key)
        if actual is None or actual < minimum:
            failures.append(f"{key}={actual} (minimum {minimum})")
    if failures:
        report["threshold_failures"] = failures
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print("\nEVALUATION GATE FAILED: " + "; ".join(failures))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-judge", action="store_true", help="skip LLM-as-judge faithfulness scoring")
    parser.add_argument("--baseline", action="store_true", help="also judge a no-RAG baseline for fabrication")
    parser.add_argument("--pause", type=float, default=0.0, help="seconds to wait between questions")
    parser.add_argument("--token-budget", type=int,
                        help="stop (resumably) after this many answer-model tokens, leaving quota for the chat app")
    parser.add_argument("--resume", action="store_true", help="continue from the saved progress file")
    parser.add_argument("--retrieval-only", action="store_true",
                        help="route and retrieve only: no answer, judge, or baseline model calls")
    parser.add_argument("--out", type=Path, default=REPORT_PATH, help="report path (default tests/eval_report.json)")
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
    try:
        report = run(use_judge=not args.no_judge, baseline=args.baseline, thresholds=thresholds,
                     pause=args.pause, resume=args.resume, retrieval_only=args.retrieval_only,
                     report_path=args.out, token_budget=args.token_budget)
    except TokenBudgetReached as exc:
        raise SystemExit(f"\nStopped at the token budget: {exc}. Progress is saved in {progress_path(args.out)}; "
                         f"rerun with --resume to continue.")
    except DailyQuotaExceeded as exc:
        raise SystemExit(f"\nStopped: daily model quota reached. Progress is saved in {progress_path(args.out)}; "
                         f"rerun with --resume once the quota resets.\n{exc}")
    if report.get("threshold_failures"):
        raise SystemExit(1)
