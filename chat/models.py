import uuid

from django.conf import settings
from django.db import models


class Conversation(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="conversations")
    title = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "chat conversation"
        verbose_name_plural = "chat conversations"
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

    class Meta:
        verbose_name = "Face ID profile"
        verbose_name_plural = "Face ID profiles"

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
    CATEGORY_CHOICES = [
        ("account", "Account access"),
        ("network", "Network / VPN"),
        ("hardware", "Hardware"),
        ("software", "Software"),
        ("other", "Other"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tickets")
    summary = models.TextField()
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default="normal")
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="open")
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="assigned_tickets"
    )
    category = models.CharField(max_length=16, choices=CATEGORY_CHOICES, default="other")
    recommended_priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, blank=True)
    triage_confidence = models.FloatField(null=True, blank=True)
    triage_reason = models.CharField(max_length=500, blank=True)
    triage_details = models.JSONField(default=dict, blank=True)
    suggested_resolution = models.TextField(blank=True)
    idempotency_key = models.CharField(max_length=64, unique=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "support ticket"
        verbose_name_plural = "support tickets"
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
    REVIEW_STATUS_CHOICES = [("not_needed", "Not needed"), ("pending", "Pending review"), ("reviewed", "Reviewed")]
    REVIEW_CATEGORY_CHOICES = [
        ("", "Unclassified"),
        ("wrong_answer", "Wrong answer"),
        ("retrieval_gap", "Missing or wrong source"),
        ("citation_issue", "Citation issue"),
        ("other", "Other"),
    ]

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
    feedback_review_status = models.CharField(max_length=16, choices=REVIEW_STATUS_CHOICES, default="not_needed")
    feedback_review_category = models.CharField(max_length=24, choices=REVIEW_CATEGORY_CHOICES, blank=True)
    feedback_review_notes = models.TextField(
        blank=True,
        help_text="Enter a de-identified expected correction before approving this case for evaluation export.",
    )
    feedback_eval_approved = models.BooleanField(default=False)
    feedback_reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "chat message"
        verbose_name_plural = "chat messages"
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
        verbose_name = "policy document"
        verbose_name_plural = "policy documents"
        constraints = [models.UniqueConstraint(fields=["domain", "source"], name="unique_knowledge_source")]
        ordering = ["domain", "source"]


class TicketComment(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="ticket_comments")
    body = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "ticket comment"
        verbose_name_plural = "ticket comments"
        ordering = ["created_at"]


class AuditEvent(models.Model):
    """PII-minimized operational event record used for reliability and governance review."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    event_type = models.CharField(max_length=64)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "activity log entry"
        verbose_name_plural = "activity log"
        ordering = ["-created_at"]


class KnowledgeIngestionJob(models.Model):
    """Durable queue entry for parsing and indexing staff-supplied knowledge."""

    STATUS_CHOICES = [
        ("queued", "Queued"),
        ("processing", "Processing"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    ]

    domain = models.CharField(max_length=32, choices=KnowledgeDocument.DOMAIN_CHOICES)
    source_name = models.CharField(max_length=255)
    source_type = models.CharField(max_length=16, choices=[("upload", "Upload"), ("manual", "Manual")])
    file = models.FileField(upload_to="knowledge-ingestion/queued/")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="knowledge_ingestion_jobs")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="queued", db_index=True)
    error = models.CharField(max_length=500, blank=True)
    chunks_added = models.PositiveIntegerField(null=True, blank=True)
    document_version = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "document upload"
        verbose_name_plural = "document uploads"
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.domain}: {self.source_name} ({self.status})"


class SupportAction(models.Model):
    """Allowlisted ticket changes that require a staff approval before execution."""

    ACTION_CHOICES = [("priority", "Change ticket priority"), ("status", "Change ticket status")]
    STATUS_CHOICES = [("pending", "Pending approval"), ("approved", "Approved"), ("rejected", "Rejected")]

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="proposed_actions")
    action_type = models.CharField(max_length=16, choices=ACTION_CHOICES)
    proposed_value = models.CharField(max_length=16)
    rationale = models.CharField(max_length=500)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="requested_support_actions")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending", db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_support_actions"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "approval request"
        verbose_name_plural = "approval requests"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.ticket.number}: {self.get_action_type_display()} → {self.proposed_value} ({self.status})"
