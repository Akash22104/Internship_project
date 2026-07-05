"""Manual/spot-check eval: run representative questions per domain through the orchestrator
and print the routing decision + answer so you can visually confirm correctness.

Run with: python -m tests.eval_questions
"""

from agents.orchestrator import ask

EVAL_QUESTIONS = [
    ("hr_policy", "How many casual leaves do I get per year?"),
    ("it_helpdesk", "How do I reset my VPN password?"),
    ("tech_docs", "What does the auth-service /login endpoint return?"),
    ("project_knowledge", "What were the action items from the Sprint 12 planning meeting?"),
    ("people_asset", "Who on the team knows Kubernetes?"),
    ("multi-domain", "What tools do I need installed and what's our leave policy for a new hire?"),
]


def main() -> None:
    for expected_domain, question in EVAL_QUESTIONS:
        result = ask(question)
        print("=" * 80)
        print(f"Q: {question}")
        print(f"Expected domain: {expected_domain} | Routed to: {result['route']}")
        print("-" * 80)
        print(result["final_answer"])
        print()


if __name__ == "__main__":
    main()
