"""Django admin, simplified for non-technical staff.

Each section has plain-language names, a one-line explanation (``help_text``, shown by
templates/admin/change_list.html), a short list of useful columns, and no "Add" button for
records the application creates itself. The home page is built in chat/admin_home.py.
"""

from django import forms
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.contrib.auth.models import Permission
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

User = get_user_model()

admin.site.site_header = "Employee Assistant Admin"
admin.site.site_title = "Employee Assistant Admin"
admin.site.index_title = "Home"
admin.site.site_url = "/"
admin.site.enable_nav_sidebar = False  # the home page's task cards replace the technical side menu


class PlainTitlesMixin:
    """List pages titled "Support tickets" instead of "Select support ticket to change"."""

    def changelist_view(self, request, extra_context=None):
        extra_context = {"title": self.model._meta.verbose_name_plural.capitalize(), **(extra_context or {})}
        return super().changelist_view(request, extra_context)

    def render_change_form(self, request, context, *args, **kwargs):
        # One clear Save button instead of three.
        context.update({"show_save_and_add_another": False, "show_save_and_continue": False})
        return super().render_change_form(request, context, *args, **kwargs)


class ReadOnlyRecordMixin(PlainTitlesMixin):
    """For records the app writes itself: viewable, never hand-edited or hand-created."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------

# Plain-language checkboxes mapped to the app's permissions.
ACCESS_PERMISSIONS = {
    "can_upload_policies": ("manage_knowledge_base", "Can upload and manage policy documents",
                            "Shows Upload document and Add policy/data in the assistant."),
    "can_view_analytics": ("view_organization_analytics", "Can see usage analytics",
                           "Shows the Analytics page in the assistant."),
    "can_manage_tickets": ("manage_tickets", "Can manage support tickets",
                           "Lets this person update tickets and propose changes for approval."),
}


def _permission(codename):
    return Permission.objects.get(content_type__app_label="chat", codename=codename)


class SimpleUserChangeForm(UserChangeForm):
    can_upload_policies = forms.BooleanField(required=False)
    can_view_analytics = forms.BooleanField(required=False)
    can_manage_tickets = forms.BooleanField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name, (codename, label, help_text) in ACCESS_PERMISSIONS.items():
            field = self.fields[field_name]
            field.label, field.help_text = label, help_text
            if self.instance.pk:
                field.initial = self.instance.has_perm(f"chat.{codename}")
        if "password" in self.fields:
            self.fields["password"].widget.template_name = "chat/widgets/password_simple.html"
            self.fields["password"].help_text = ""
        labels = {
            "is_active": ("Account is active", "Untick to block sign-in without deleting the account."),
            "is_staff": ("Can open this admin site", "Needed to manage people, tickets, and documents here."),
            "is_superuser": ("Full control (superuser)", "Can do everything, including on this page. Give sparingly."),
            "groups": ("Groups", None),
            "user_permissions": ("Individual permissions", "Fine-grained permissions. The checkboxes above cover the usual cases."),
        }
        for name, (label, help_text) in labels.items():
            if name in self.fields:
                self.fields[name].label = label
                if help_text:
                    self.fields[name].help_text = help_text


if admin.site.is_registered(User):
    admin.site.unregister(User)  # replace Django's default user page with the simpler one below


@admin.register(User)
class SimpleUserAdmin(PlainTitlesMixin, UserAdmin):
    form = SimpleUserChangeForm
    help_text = "Everyone who can sign in to the assistant. Open a person to reset their password or change what they can do."
    form_help_text = "Tick what this person is allowed to do, then click Save."
    list_display = ("username", "full_name", "email", "admin_access", "uploads_policies", "is_active")
    list_filter = ("is_active", "is_staff")
    search_fields = ("username", "first_name", "last_name", "email")
    ordering = ("username",)
    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Name and email", {"fields": ("first_name", "last_name", "email")}),
        ("What this person can do", {
            "fields": ("is_active", "is_staff", "can_upload_policies", "can_view_analytics", "can_manage_tickets"),
        }),
        ("Advanced (rarely needed)", {
            "classes": ("collapse",),
            "fields": ("is_superuser", "groups", "user_permissions"),
        }),
        ("Sign-in history", {"classes": ("collapse",), "fields": ("last_login", "date_joined")}),
    )

    @admin.display(description="Name")
    def full_name(self, obj):
        return obj.get_full_name() or "—"

    @admin.display(description="Admin access", boolean=True)
    def admin_access(self, obj):
        return obj.is_staff

    @admin.display(description="Uploads policies", boolean=True)
    def uploads_policies(self, obj):
        return obj.has_perm("chat.manage_knowledge_base")

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        if not isinstance(form, SimpleUserChangeForm):
            return  # the "add person" form has no access checkboxes
        user = form.instance
        for field_name, (codename, _, _) in ACCESS_PERMISSIONS.items():
            permission = _permission(codename)
            if form.cleaned_data.get(field_name):
                user.user_permissions.add(permission)
            else:
                user.user_permissions.remove(permission)


# ---------------------------------------------------------------------------
# Support
# ---------------------------------------------------------------------------

class TicketCommentInline(admin.StackedInline):
    model = TicketComment
    extra = 0
    verbose_name = "comment"
    verbose_name_plural = "Comments"


@admin.register(Ticket)
class TicketAdmin(PlainTitlesMixin, admin.ModelAdmin):
    help_text = ("IT tickets raised through the assistant. Change Status, Priority, or Assigned to "
                 "directly in the list, then click Save at the bottom.")
    list_display = ("number", "summary_short", "raised_by", "priority", "status", "assigned_to", "updated_at")
    list_display_links = ("number", "summary_short")
    list_editable = ("priority", "status", "assigned_to")
    list_filter = ("status", "priority", "category")
    search_fields = ("summary", "user__username")
    actions = None  # the only bulk action would be delete; open a ticket to delete it
    inlines = [TicketCommentInline]
    readonly_fields = ("user", "category", "recommended_priority", "triage_confidence", "triage_reason",
                       "triage_details", "suggested_resolution", "created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("user", "summary", "status", "priority", "assigned_to")}),
        ("AI suggestions (read-only)", {
            "classes": ("collapse",),
            "fields": ("category", "recommended_priority", "triage_confidence", "triage_reason",
                       "triage_details", "suggested_resolution"),
        }),
        ("Dates", {"classes": ("collapse",), "fields": ("created_at", "updated_at")}),
    )

    def has_add_permission(self, request):
        return False  # tickets are raised by employees through the assistant

    @admin.display(description="Problem")
    def summary_short(self, obj):
        return obj.summary if len(obj.summary) <= 70 else obj.summary[:67] + "…"

    @admin.display(description="Raised by", ordering="user__username")
    def raised_by(self, obj):
        return obj.user


@admin.register(TicketComment)
class TicketCommentAdmin(admin.ModelAdmin):
    help_text = "Comments are easier to read on the ticket itself."
    list_display = ("ticket", "author", "created_at")
    search_fields = ("body",)

    def has_module_permission(self, request):
        return False  # shown inside each ticket instead of as its own section


@admin.register(SupportAction)
class SupportActionAdmin(PlainTitlesMixin, admin.ModelAdmin):
    help_text = ("Proposed ticket changes waiting for a decision. Click Approve or Reject on a row. "
                 "Someone other than the requester must decide.")
    list_display = ("ticket", "change", "rationale", "requested_by", "created_at")
    list_filter = ("status", "action_type")
    actions = ("approve_actions", "reject_actions")

    def has_add_permission(self, request):
        return False  # proposals are created from the ticket workflow

    def has_change_permission(self, request, obj=None):
        return False  # decisions go through the approve/reject actions, which enforce two people

    def get_list_display(self, request):
        # Built per request (not stored on the shared admin instance) so the column knows who
        # is looking and can hide buttons on their own requests.
        def decision(obj):
            return self._decision_cell(obj, request.user.id)

        decision.short_description = "Decision"
        return (*self.list_display[:4], decision, *self.list_display[4:])

    def get_urls(self):
        from django.urls import path

        custom = [path("<int:pk>/decide/<str:decision>/", self.admin_site.admin_view(self.decide_view),
                       name="chat_supportaction_decide")]
        return custom + super().get_urls()

    def decide_view(self, request, pk, decision):
        from django.http import HttpResponseNotAllowed
        from django.shortcuts import redirect

        if request.method != "POST" or decision not in {"approve", "reject"}:
            return HttpResponseNotAllowed(["POST"])
        if not self.has_view_permission(request):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied
        self._decide(request, SupportAction.objects.filter(pk=pk), approve=decision == "approve")
        return redirect(request.META.get("HTTP_REFERER") or "admin:chat_supportaction_changelist")

    def _decision_cell(self, obj, viewer_id):
        from django.urls import reverse
        from django.utils.html import format_html

        if obj.status != "pending":
            by = f" by {obj.reviewed_by}" if obj.reviewed_by else ""
            return f"{obj.get_status_display()}{by}"
        if obj.requested_by_id == viewer_id:
            return "Waiting for someone else"
        # Buttons submit the surrounding changelist form (which carries the CSRF token) to a
        # dedicated URL, so no nested forms are needed.
        approve = reverse("admin:chat_supportaction_decide", args=[obj.pk, "approve"])
        reject = reverse("admin:chat_supportaction_decide", args=[obj.pk, "reject"])
        return format_html(
            '<button type="submit" class="decide-btn approve" formaction="{}" formmethod="post">Approve</button> '
            '<button type="submit" class="decide-btn reject" formaction="{}" formmethod="post">Reject</button>',
            approve, reject,
        )

    @admin.display(description="Requested change")
    def change(self, obj):
        return f"{obj.get_action_type_display()} → {obj.proposed_value}"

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
        self.message_user(request, f"Decided {changed} request(s). Your own requests and finished ones were skipped.")

    @admin.action(description="Approve selected requests", permissions=["view"])
    def approve_actions(self, request, queryset):
        self._decide(request, queryset, approve=True)

    @admin.action(description="Reject selected requests", permissions=["view"])
    def reject_actions(self, request, queryset):
        self._decide(request, queryset, approve=False)


# ---------------------------------------------------------------------------
# Knowledge base
# ---------------------------------------------------------------------------

@admin.register(KnowledgeDocument)
class KnowledgeDocumentAdmin(PlainTitlesMixin, admin.ModelAdmin):
    help_text = ("Documents the assistant answers from. To add one, use Upload document or "
                 "Add policy/data in the assistant's sidebar.")
    list_display = ("source", "domain", "version", "uploaded_by", "reviewed_at")
    list_filter = ("domain",)
    search_fields = ("source",)
    readonly_fields = ("domain", "source", "source_type", "version", "uploaded_by", "content_sha256",
                       "created_at", "reviewed_at")

    def has_add_permission(self, request):
        return False  # documents must go through the upload pipeline to be indexed


@admin.register(KnowledgeIngestionJob)
class KnowledgeIngestionJobAdmin(ReadOnlyRecordMixin, admin.ModelAdmin):
    help_text = ("Progress of each document upload. Completed means the assistant can use it. "
                 "Open a failed upload to see the reason.")
    list_display = ("source_name", "domain", "status", "chunks_added", "created_by", "created_at")
    list_filter = ("status", "domain")
    search_fields = ("source_name", "error")
    ordering = ("-created_at",)

    def has_delete_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# Answer quality
# ---------------------------------------------------------------------------

class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    readonly_fields = ("role", "content", "route", "feedback", "created_at")
    exclude = ("retrieved_chunks",)
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Message)
class MessageAdmin(PlainTitlesMixin, admin.ModelAdmin):
    help_text = ("Answers employees rated. To review a complaint, open it, choose a review category and "
                 "write a short note, then save. Approved examples can be exported for testing the assistant.")
    list_display = ("short_content", "rating", "feedback_note", "feedback_review_status", "employee", "created_at")
    list_filter = ("feedback", "feedback_review_status", "feedback_review_category")
    search_fields = ("content", "feedback_note", "conversation__user__username")
    actions = ("mark_feedback_reviewed", "approve_feedback_for_eval")
    readonly_fields = ("conversation", "role", "content", "route", "evidence_score", "evidence_label",
                       "feedback", "feedback_note", "created_at", "feedback_reviewed_at")
    fieldsets = (
        ("The answer", {"fields": ("conversation", "content", "feedback", "feedback_note")}),
        ("Your review", {"fields": ("feedback_review_status", "feedback_review_category",
                                    "feedback_review_notes", "feedback_eval_approved")}),
        ("Technical details", {"classes": ("collapse",),
                               "fields": ("role", "route", "evidence_score", "evidence_label",
                                          "created_at", "feedback_reviewed_at")}),
    )

    def has_add_permission(self, request):
        return False

    @admin.display(description="Answer")
    def short_content(self, obj):
        return obj.content if len(obj.content) <= 80 else obj.content[:77] + "…"

    @admin.display(description="Rating", ordering="feedback")
    def rating(self, obj):
        return {1: "👍", -1: "👎"}.get(obj.feedback, "—")

    @admin.display(description="Employee", ordering="conversation__user__username")
    def employee(self, obj):
        return obj.conversation.user

    @admin.action(description="Mark selected complaints as reviewed")
    def mark_feedback_reviewed(self, request, queryset):
        queryset.filter(feedback=-1).update(feedback_review_status="reviewed", feedback_reviewed_at=timezone.now())

    @admin.action(description="Approve reviewed complaints for the test set")
    def approve_feedback_for_eval(self, request, queryset):
        eligible = queryset.filter(
            feedback=-1,
            feedback_review_status="reviewed",
        ).exclude(feedback_review_category="").exclude(feedback_review_notes="")
        approved = eligible.update(feedback_eval_approved=True)
        self.message_user(request, f"Approved {approved} reviewed example(s) for the test set.")


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

@admin.register(Conversation)
class ConversationAdmin(ReadOnlyRecordMixin, admin.ModelAdmin):
    help_text = "Every chat, per employee. Open one to read the full conversation."
    list_display = ("title", "user", "updated_at")
    list_filter = ("user",)
    search_fields = ("title", "user__username")
    inlines = [MessageInline]


@admin.register(AuditEvent)
class AuditEventAdmin(ReadOnlyRecordMixin, admin.ModelAdmin):
    help_text = "A permanent record of important events: sign-ins, uploads, tickets, and approvals."
    list_display = ("event", "actor", "created_at")
    list_filter = ("event_type",)
    search_fields = ("event_type", "actor__username")

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="What happened", ordering="event_type")
    def event(self, obj):
        return obj.event_type.replace("_", " ").capitalize()
