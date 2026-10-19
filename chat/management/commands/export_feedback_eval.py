import json
from pathlib import Path

from django.core.management.base import BaseCommand

from chat.models import Message


class Command(BaseCommand):
    help = "Export human-reviewed and explicitly approved feedback for evaluation-set curation."

    def add_arguments(self, parser):
        parser.add_argument("--output", default="tests/feedback_eval_cases.jsonl")

    def handle(self, *args, **options):
        cases = []
        messages = Message.objects.filter(
            role="assistant",
            feedback=-1,
            feedback_review_status="reviewed",
            feedback_eval_approved=True,
        ).select_related("conversation").order_by("id")
        for message in messages.iterator():
            question = (
                message.conversation.messages.filter(role="user", id__lt=message.id)
                .order_by("-id")
                .values_list("content", flat=True)
                .first()
            )
            if not question or not message.feedback_review_category or not message.feedback_review_notes:
                continue
            cases.append(
                {
                    "question": question,
                    "answer": message.content,
                    "context": message.retrieved_chunks,
                    "route": message.route,
                    "issue_category": message.feedback_review_category,
                    "reviewer_reference": message.feedback_review_notes,
                }
            )

        output = Path(options["output"])
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8") as handle:
            for case in cases:
                handle.write(json.dumps(case, ensure_ascii=False) + "\n")
        self.stdout.write(self.style.SUCCESS(f"Exported {len(cases)} approved example(s) to {output}."))
