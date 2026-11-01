"""Builds the simplified admin home page: plain-language task cards and "needs attention" counts.

Every card and count is shown only to staff who can view the underlying records, so the page
never advertises sections a user cannot open.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import reverse

from .models import (
    AuditEvent,
    Conversation,
    KnowledgeDocument,
    KnowledgeIngestionJob,
    Message,
    SupportAction,
    Ticket,
)


def _can_view(user, model) -> bool:
    opts = model._meta
    return user.has_perm(f"{opts.app_label}.view_{opts.model_name}") or user.has_perm(
        f"{opts.app_label}.change_{opts.model_name}"
    )


def _url(model, action="changelist", query=""):
    opts = model._meta
    return reverse(f"admin:{opts.app_label}_{opts.model_name}_{action}") + (f"?{query}" if query else "")


def attention_items(user) -> list[dict]:
    """Counts of things waiting for a person, each linking to the filtered list."""
    items = []
    if _can_view(user, Ticket):
        count = Ticket.objects.filter(status__in=["open", "in_progress"]).count()
        items.append({"label": "Open support tickets", "count": count,
                      "url": _url(Ticket, query="status__in=open,in_progress")})
    if _can_view(user, SupportAction):
        count = SupportAction.objects.filter(status="pending").count()
        items.append({"label": "Approvals waiting", "count": count,
                      "url": _url(SupportAction, query="status__exact=pending")})
    if _can_view(user, Message):
        count = Message.objects.filter(feedback=-1, feedback_review_status="pending").count()
        items.append({"label": "Answer complaints to review", "count": count,
                      "url": _url(Message, query="feedback__exact=-1&feedback_review_status__exact=pending")})
    if _can_view(user, KnowledgeIngestionJob):
        count = KnowledgeIngestionJob.objects.filter(status="failed").count()
        items.append({"label": "Failed document uploads", "count": count,
                      "url": _url(KnowledgeIngestionJob, query="status__exact=failed")})
    return items


def sections(user) -> list[dict]:
    """Task cards grouped by what an administrator is trying to do."""
    User = get_user_model()
    plan = [
        ("People and access", [
            (User, "People", "Add employees, reset passwords, and choose what each person is allowed to do.",
             "Add a person"),
        ]),
        ("Support", [
            (Ticket, "Support tickets", "See IT tickets raised through the assistant, change their status, and assign them.",
             None),
            (SupportAction, "Approval requests", "Approve or reject proposed ticket changes. A second person must approve.",
             None),
        ]),
        ("Knowledge base", [
            (KnowledgeDocument, "Policy documents", "Every document the assistant answers from. Upload new ones from the assistant's sidebar.",
             None),
            (KnowledgeIngestionJob, "Document uploads", "Check whether an uploaded document finished indexing or failed.",
             None),
        ]),
        ("Answer quality", [
            (Message, "Answer feedback", "Answers that employees marked with thumbs up or down. Review the complaints.",
             None),
        ]),
    ]
    advanced = [
        (Conversation, "Chat conversations", "Full chat history, per employee."),
        (AuditEvent, "Activity log", "A read-only record of sign-ins, uploads, and ticket changes."),
        (Group, "Groups", "Optional: give the same access to several people at once."),
    ]

    result = []
    for title, cards in plan:
        visible = []
        for model, name, description, add_label in cards:
            if not _can_view(user, model):
                continue
            card = {"name": name, "description": description, "url": _url(model)}
            if model is Message:
                card["url"] = _url(Message, query="feedback__isnull=False")
            opts = model._meta
            if add_label and user.has_perm(f"{opts.app_label}.add_{opts.model_name}"):
                card["add_url"], card["add_label"] = _url(model, "add"), add_label
            visible.append(card)
        if visible:
            result.append({"title": title, "cards": visible})

    more = [{"name": n, "description": d, "url": _url(m)} for m, n, d in advanced if _can_view(user, m)]
    if more:
        result.append({"title": "Records and advanced settings", "cards": more, "compact": True})
    return result
