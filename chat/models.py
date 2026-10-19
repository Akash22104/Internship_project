import uuid

from django.conf import settings
from django.db import models


class Conversation(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="conversations")
    title = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        permissions = [
            ("view_organization_analytics", "Can view organization-wide analytics"),
        ]

    def __str__(self):
        return f"{self.user.username}: {self.title or self.pk}"


class FaceProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="face_profile")
    reference_image = models.FileField(upload_to="face_profiles/")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Face profile for {self.user.username}"


class Ticket(models.Model):
    STATUS_CHOICES = [
        ("open", "Open"),
        ("in_progress", "In progress"),
        ("resolved", "Resolved"),
        ("closed", "Closed"),
    ]
    PRIORITY_CHOICES = [("low", "Low"), ("normal", "Normal"), ("high", "High"), ("urgent", "Urgent")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tickets")
    summary = models.TextField()
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default="normal")
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="open")
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="assigned_tickets"
    )
    idempotency_key = models.CharField(max_length=64, unique=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [
            ("manage_tickets", "Can manage support tickets"),
        ]

    @property
    def number(self) -> str:
        return f"T-{self.id:05d}"

    def __str__(self):
        return f"{self.number} [{self.status}] {self.summary[:40]}"


class Message(models.Model):
    ROLE_CHOICES = [("user", "User"), ("assistant", "Assistant")]
    FEEDBACK_CHOICES = [(1, "Thumbs up"), (-1, "Thumbs down")]

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    content = models.TextField()
    # Assistant-only metadata:
    route = models.JSONField(default=list, blank=True)  # which agents answered
    retrieved_chunks = models.JSONField(default=list, blank=True)  # [{"domain", "source", "text"}, ...]
    evidence_score = models.FloatField(null=True, blank=True)
    evidence_label = models.CharField(max_length=20, default="unverified")
    feedback = models.SmallIntegerField(choices=FEEDBACK_CHOICES, null=True, blank=True)
    feedback_note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        permissions = [
            ("manage_knowledge_base", "Can manage the knowledge base"),
        ]

    def __str__(self):
        return f"[{self.role}] {self.content[:40]}"


class KnowledgeDocument(models.Model):
    """Governance metadata for staff-supplied knowledge-base material."""

    DOMAIN_CHOICES = [
        ("hr_policy", "HR policy"),
        ("it_helpdesk", "IT helpdesk"),
        ("tech_docs", "Technical docs"),
        ("project_knowledge", "Project knowledge"),
    ]

    domain = models.CharField(max_length=32, choices=DOMAIN_CHOICES)
    source = models.CharField(max_length=255)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="knowledge_documents")
    content_sha256 = models.CharField(max_length=64)
    version = models.PositiveIntegerField(default=1)
    source_type = models.CharField(max_length=16, choices=[("upload", "Upload"), ("manual", "Manual")])
    reviewed_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["domain", "source"], name="unique_knowledge_source")]
        ordering = ["domain", "source"]


class TicketComment(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="ticket_comments")
    body = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class AuditEvent(models.Model):
    """PII-minimized operational event record used for reliability and governance review."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    event_type = models.CharField(max_length=64)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
