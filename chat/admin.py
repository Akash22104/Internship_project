from django.contrib import admin
from django.db import transaction
from django.utils import timezone

from .models import (
    AuditEvent,
    Conversation,
    KnowledgeDocument,
    KnowledgeIngestionJob,
    Message,
    SupportAction,
    Ticket,
    TicketComment,
)


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    readonly_fields = ("role", "content", "route", "feedback", "created_at")
    exclude = ("retrieved_chunks",)


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "title", "updated_at")
    list_filter = ("user",)
    inlines = [MessageInline]


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = (
        "id", "conversation", "role", "short_content", "route", "feedback", "feedback_review_status",
        "feedback_review_category", "feedback_eval_approved", "created_at",
    )
    list_filter = ("role", "feedback", "feedback_review_status", "feedback_review_category")
    actions = ("mark_feedback_reviewed", "approve_feedback_for_eval")

    @admin.action(description="Mark selected feedback as reviewed")
    def mark_feedback_reviewed(self, request, queryset):
        queryset.filter(feedback=-1).update(feedback_review_status="reviewed", feedback_reviewed_at=timezone.now())

    @admin.action(description="Approve reviewed, de-identified feedback for evaluation export")
    def approve_feedback_for_eval(self, request, queryset):
        eligible = queryset.filter(
            feedback=-1,
            feedback_review_status="reviewed",
        ).exclude(feedback_review_category="").exclude(feedback_review_notes="")
        approved = eligible.update(feedback_eval_approved=True)
        self.message_user(request, f"Approved {approved} reviewed example(s) for eval export.")

    @admin.display(description="content")
    def short_content(self, obj):
        return obj.content[:60]


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ("number", "user", "category", "priority", "recommended_priority", "status", "assigned_to", "summary", "updated_at")
    list_filter = ("status", "priority", "recommended_priority", "category")
    list_editable = ("priority", "status", "assigned_to")


@admin.register(KnowledgeDocument)
class KnowledgeDocumentAdmin(admin.ModelAdmin):
    list_display = ("source", "domain", "source_type", "version", "uploaded_by", "reviewed_at")
    list_filter = ("domain", "source_type")
    search_fields = ("source",)
    readonly_fields = ("content_sha256", "created_at", "reviewed_at")


@admin.register(TicketComment)
class TicketCommentAdmin(admin.ModelAdmin):
    list_display = ("ticket", "author", "created_at")
    search_fields = ("body",)


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("event_type", "actor", "created_at")
    list_filter = ("event_type",)
    readonly_fields = ("actor", "event_type", "metadata", "created_at")


@admin.register(KnowledgeIngestionJob)
class KnowledgeIngestionJobAdmin(admin.ModelAdmin):
    list_display = ("id", "domain", "source_name", "source_type", "status", "chunks_added", "document_version", "created_at")
    list_filter = ("status", "domain", "source_type")
    search_fields = ("source_name", "error")
    readonly_fields = tuple(field.name for field in KnowledgeIngestionJob._meta.fields)
    ordering = ("-created_at",)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SupportAction)
class SupportActionAdmin(admin.ModelAdmin):
    list_display = ("id", "ticket", "action_type", "proposed_value", "requested_by", "status", "reviewed_by", "created_at")
    list_filter = ("status", "action_type")
    actions = ("approve_actions", "reject_actions")

    def get_readonly_fields(self, request, obj=None):
        if obj:
            return tuple(field.name for field in SupportAction._meta.fields)
        return ("status", "reviewed_by", "reviewed_at", "created_at")

    def _decide(self, request, queryset, approve):
        changed = 0
        for action in queryset.select_related("ticket", "requested_by"):
            if action.status != "pending" or action.requested_by_id == request.user.id:
                continue
            with transaction.atomic():
                action.status = "approved" if approve else "rejected"
                action.reviewed_by = request.user
                action.reviewed_at = timezone.now()
                action.save(update_fields=["status", "reviewed_by", "reviewed_at"])
                if approve:
                    setattr(action.ticket, action.action_type, action.proposed_value)
                    action.ticket.save(update_fields=[action.action_type, "updated_at"])
                AuditEvent.objects.create(
                    actor=request.user,
                    event_type="support_action_decided",
                    metadata={
                        "action_id": action.pk,
                        "ticket": action.ticket.number,
                        "decision": "approve" if approve else "reject",
                    },
                )
            changed += 1
        self.message_user(request, f"Reviewed {changed} action(s).")

    @admin.action(description="Approve selected pending actions (requester cannot self-approve)")
    def approve_actions(self, request, queryset):
        self._decide(request, queryset, approve=True)

    @admin.action(description="Reject selected pending actions")
    def reject_actions(self, request, queryset):
        self._decide(request, queryset, approve=False)
