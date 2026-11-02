"""Retrieval ablation over the labelled set in tests.golden_set. Runs offline: no LLM calls.

Compares, on the same questions:
1. Retrievers  — vector only, BM25 only, hybrid (RRF), and each with cross-encoder reranking:
                 Recall@k, MRR and latency for the labelled source file.
2. Context     — what the LLM would read: the matched child chunk alone vs. the production
                 parent/window expansion under a hard gate, the soft gate (fallback to the top
                 candidates), and no gate. Measures whether the key facts are present, and size.
3. Relevance gate — sweeps the reranker threshold: share of answerable questions that keep
                 context vs. share of unanswerable questions correctly left without context.

Run:  python -m tests.ablation      (writes tests/ablation_report.json)
"""

import json
import math
import time
from pathlib import Path

from config import GATE_FALLBACK_K, RELEVANCE_THRESHOLD, RETRIEVAL_FETCH_K, RETRIEVAL_K, VECTOR_DOMAINS, get_reranker
from tests.evaluation import fact_hit
from tests.golden_set import GOLDEN_SET

KS = (1, 2, 4, 8)
THRESHOLDS = (0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
SOFT_FALLBACK_K = GATE_FALLBACK_K or 2  # compare the soft gate even when production uses the hard gate
CONTEXT_VARIANTS = {
    "child_hard": "child chunk only, hard gate",
    "expanded_hard": "parent/window expansion, hard gate",
    "expanded_soft": f"parent/window expansion, soft gate (top {SOFT_FALLBACK_K} fallback)",
    "expanded_ungated": "parent/window expansion, no gate",
}


def _source_domains(retrievers) -> dict[str, str]:
    return {doc.metadata["source"]: domain for domain, r in retrievers.items() for doc in r._index[2]}


def _rank(docs, options: set[str]) -> int | None:
    for rank, doc in enumerate(docs, start=1):
        if doc.metadata.get("source") in options:
            return rank
    return None


def _rerank(reranker, question: str, docs) -> list[tuple]:
    if not docs:
        return []
    raw = reranker.predict([(question, d.page_content) for d in docs])
    probs = [1.0 / (1.0 + math.exp(-float(s))) for s in raw]
    return sorted(zip(docs, probs), key=lambda pair: pair[1], reverse=True)


def _retrieve_all(retriever, reranker, question: str) -> dict:
    """Ranked child lists (and timings) for every retriever configuration."""
    vectordb, _, docs, bm25 = retriever._index
    timings, ranked = {}, {}

    start = time.perf_counter()
    ranked["vector"] = vectordb.similarity_search(question, k=RETRIEVAL_FETCH_K)
    timings["vector"] = time.perf_counter() - start

    start = time.perf_counter()
    ranked["bm25"] = retriever._bm25_search(question, docs, bm25)
    timings["bm25"] = time.perf_counter() - start

    start = time.perf_counter()
    ranked["hybrid"] = retriever.invoke(question)[0]
    timings["hybrid"] = time.perf_counter() - start

    start = time.perf_counter()
    scored_vector = _rerank(reranker, question, ranked["vector"])
    timings["vector+rerank"] = timings["vector"] + time.perf_counter() - start
    ranked["vector+rerank"] = [d for d, _ in scored_vector]

    start = time.perf_counter()
    scored_hybrid = _rerank(reranker, question, ranked["hybrid"])
    timings["hybrid+rerank"] = timings["hybrid"] + time.perf_counter() - start
    ranked["hybrid+rerank"] = [d for d, _ in scored_hybrid]

    return {"ranked": ranked, "timings": timings, "scored_hybrid": scored_hybrid}


def run() -> dict:
    from agents.rag_base import HybridRetriever, _expand_to_context

    reranker = get_reranker()
    if reranker is None:
        raise SystemExit("The reranker is disabled or unavailable; the ablation needs it.")
    retrievers = {d: HybridRetriever(d, RETRIEVAL_FETCH_K) for d in VECTOR_DOMAINS}
    source_domain = _source_domains(retrievers)

    configs = ["vector", "bm25", "hybrid", "vector+rerank", "hybrid+rerank"]
    rank_rows = {c: [] for c in configs}
    latency = {c: [] for c in configs}
    context_rows = []
    gate_answerable, gate_unanswerable = [], []
    per_question = []

    for case in GOLDEN_SET:
        if case["answerable"] and case["sources"]:
            groups = [set(e) if isinstance(e, list) else {e} for e in case["sources"]]
            domains = sorted({source_domain[s] for g in groups for s in g if s in source_domain})
            runs = {d: _retrieve_all(retrievers[d], reranker, case["q"]) for d in domains}

            question_ranks = {}
            for config in configs:
                ranks = []
                for group in groups:
                    domain = next((source_domain[s] for s in group if s in source_domain), None)
                    ranks.append(_rank(runs[domain]["ranked"][config], group) if domain else None)
                rank_rows[config].append(ranks)
                question_ranks[config] = ranks
                latency[config].append(sum(r["timings"][config] for r in runs.values()))

            # Context the LLM would read (rerank -> gate -> top-k -> expansion) under each variant.
            texts = {name: [] for name in CONTEXT_VARIANTS}
            best_prob = 0.0
            for domain, result in runs.items():
                top = result["scored_hybrid"][:RETRIEVAL_K]
                hard = [(d, p) for d, p in top if p >= RELEVANCE_THRESHOLD]
                soft = hard or result["scored_hybrid"][:SOFT_FALLBACK_K]
                parents = retrievers[domain].parents
                texts["child_hard"] += [d.page_content for d, _ in hard]
                texts["expanded_hard"] += [u["text"] for u in _expand_to_context(hard, parents)]
                texts["expanded_soft"] += [u["text"] for u in _expand_to_context(soft, parents)]
                texts["expanded_ungated"] += [u["text"] for u in _expand_to_context(top, parents)]
                if result["scored_hybrid"]:
                    best_prob = max(best_prob, result["scored_hybrid"][0][1])
            if case["facts"]:
                context_rows.append({
                    name: (all(fact_hit(f, "\n".join(parts)) for f in case["facts"]), sum(map(len, parts)))
                    for name, parts in texts.items()
                })
            gate_answerable.append(best_prob)
            per_question.append({"question": case["q"], "ranks": question_ranks, "top_relevance": round(best_prob, 3)})

        elif not case["answerable"] and case["domain"]:
            scored = _rerank(reranker, case["q"], retrievers[case["domain"]].invoke(case["q"])[0])
            best_prob = scored[0][1] if scored else 0.0
            gate_unanswerable.append(best_prob)
            per_question.append({
                "question": case["q"], "unanswerable": True, "top_relevance": round(best_prob, 3),
                "top_source": scored[0][0].metadata.get("source") if scored else None,
            })

    def recall_at(rows, k):
        pairs = [r for ranks in rows for r in ranks]
        return round(100 * sum(1 for r in pairs if r is not None and r <= k) / len(pairs), 1)

    def mrr(rows, k=RETRIEVAL_K):
        pairs = [r for ranks in rows for r in ranks]
        return round(sum(1 / r for r in pairs if r is not None and r <= k) / len(pairs), 3)

    retrievers_table = [
        {
            "config": config,
            **{f"recall@{k}": recall_at(rank_rows[config], k) for k in KS},
            f"mrr@{RETRIEVAL_K}": mrr(rank_rows[config]),
            "latency_ms": round(1000 * sum(latency[config]) / len(latency[config]), 1),
        }
        for config in configs
    ]

    n = len(context_rows)
    context_table = [
        {
            "context": label,
            "facts_in_context_pct": round(100 * sum(r[name][0] for r in context_rows) / n, 1),
            "mean_chars": round(sum(r[name][1] for r in context_rows) / n),
        }
        for name, label in CONTEXT_VARIANTS.items()
    ]

    gate_table = [
        {
            "threshold": t,
            "answerable_kept_pct": round(100 * sum(p >= t for p in gate_answerable) / len(gate_answerable), 1),
            "unanswerable_rejected_pct": round(100 * sum(p < t for p in gate_unanswerable) / len(gate_unanswerable), 1),
            "production": t == RELEVANCE_THRESHOLD,
        }
        for t in THRESHOLDS
    ]

    report = {
        "questions": {"retrieval": len(rank_rows["vector"]), "context": n,
                      "answerable_gate": len(gate_answerable), "unanswerable_gate": len(gate_unanswerable)},
        "retrievers": retrievers_table,
        "context": context_table,
        "relevance_gate": gate_table,
        "per_question": per_question,
    }
    path = Path(__file__).parent / "ablation_report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\n=== Retrievers ({report['questions']['retrieval']} questions) ===")
    header = ["config", *[f"recall@{k}" for k in KS], f"mrr@{RETRIEVAL_K}", "latency_ms"]
    print(" | ".join(f"{h:>13}" for h in header))
    for row in retrievers_table:
        print(" | ".join(f"{str(row[h]):>13}" for h in header))
    print(f"\n=== Context sent to the LLM ({n} questions with key facts) ===")
    for row in context_table:
        print(f"{row['context']:52s} facts present {row['facts_in_context_pct']:5.1f}%   mean {row['mean_chars']} chars")
    print(f"\n=== Relevance gate ({len(gate_answerable)} answerable / {len(gate_unanswerable)} unanswerable) ===")
    for row in gate_table:
        mark = "  <- production" if row["production"] else ""
        print(f"threshold {row['threshold']:.2f}: answerable kept {row['answerable_kept_pct']:5.1f}%   "
              f"unanswerable rejected {row['unanswerable_rejected_pct']:5.1f}%{mark}")
    print(f"\nFull report: {path}")
    return report


if __name__ == "__main__":
    run()
