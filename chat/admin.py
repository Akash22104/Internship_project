from django.contrib import admin

from .models import AuditEvent, Conversation, KnowledgeDocument, Message, Ticket, TicketComment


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
    list_display = ("id", "conversation", "role", "short_content", "route", "feedback", "created_at")
    list_filter = ("role", "feedback")

    @admin.display(description="content")
    def short_content(self, obj):
        return obj.content[:60]


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ("number", "user", "priority", "status", "assigned_to", "summary", "updated_at")
    list_filter = ("status", "priority")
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
