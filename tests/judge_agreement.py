"""Check the LLM faithfulness judge against human labels (Cohen's kappa).

1. Export a labelling sheet from the latest evaluation report:
       python -m tests.judge_agreement export --n 30
   This writes tests/judge_labels.csv with the question, retrieved context, and answer for a
   random sample of judged answers. The judge's verdict is NOT included, so labels are blind.
2. Fill the `human_faithful` column with yes/no: is every company-specific claim in the answer
   supported by the context?
3. Score agreement:
       python -m tests.judge_agreement score
"""

import argparse
import csv
import json
import random
from pathlib import Path

HERE = Path(__file__).parent
REPORT = HERE / "eval_report.json"
SHEET = HERE / "judge_labels.csv"


def cohen_kappa(a: list[bool], b: list[bool]) -> float | None:
    n = len(a)
    if not n:
        return None
    observed = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    expected = pa * pb + (1 - pa) * (1 - pb)
    return 1.0 if expected == 1 else round((observed - expected) / (1 - expected), 3)


def export(n: int, seed: int) -> None:
    results = json.loads(REPORT.read_text(encoding="utf-8"))["results"]
    judged = [r for r in results if r.get("faithful") is not None]
    sample = random.Random(seed).sample(judged, min(n, len(judged)))
    with SHEET.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["question", "context", "answer", "human_faithful"])
        for r in sample:
            # Reports from before context was stored only list the sources; open those files to label.
            context = r.get("context") or "See sources: " + ", ".join(s for group in r["retrieved_sources"] for s in group)
            writer.writerow([r["question"], context, r["answer"], ""])
    print(f"Wrote {len(sample)} rows to {SHEET}. Fill human_faithful with yes/no, then run `score`.")


def score() -> None:
    judge = {r["question"]: r["faithful"] for r in json.loads(REPORT.read_text(encoding="utf-8"))["results"]}
    human, model, disagreements = [], [], []
    with SHEET.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            label = row["human_faithful"].strip().lower()
            if label not in {"yes", "no", "y", "n", "true", "false", "1", "0"}:
                continue
            h = label in {"yes", "y", "true", "1"}
            m = judge.get(row["question"])
            if m is None:
                continue
            human.append(h)
            model.append(m)
            if h != m:
                disagreements.append((row["question"], h, m))
    if not human:
        raise SystemExit(f"No labelled rows found in {SHEET}.")
    agreement = round(100 * sum(h == m for h, m in zip(human, model)) / len(human), 1)
    print(f"Labelled rows      : {len(human)}")
    print(f"Raw agreement      : {agreement}%")
    print(f"Cohen's kappa      : {cohen_kappa(human, model)}")
    print(f"Human faithful rate: {round(100 * sum(human) / len(human), 1)}%   judge: {round(100 * sum(model) / len(model), 1)}%")
    for question, h, m in disagreements:
        print(f"  disagree: human={'yes' if h else 'no'} judge={'yes' if m else 'no'} | {question}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    exp = sub.add_parser("export")
    exp.add_argument("--n", type=int, default=30)
    exp.add_argument("--seed", type=int, default=7)
    sub.add_parser("score")
    args = parser.parse_args()
    export(args.n, args.seed) if args.command == "export" else score()
