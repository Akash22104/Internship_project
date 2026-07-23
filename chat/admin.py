from django.contrib import admin

from .models import Conversation, Message, Ticket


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
    list_display = ("number", "user", "status", "summary", "created_at")
    list_filter = ("status",)
    list_editable = ("status",)
