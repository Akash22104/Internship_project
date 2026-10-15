from django.conf import settings
from django.db import models


class Conversation(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="conversations")
    title = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.user.username}: {self.title or self.pk}"


class FaceProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="face_profile")
    reference_image = models.FileField(upload_to="face_profiles/")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Face profile for {self.user.username}"


class Ticket(models.Model):
    STATUS_CHOICES = [("open", "Open"), ("closed", "Closed")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tickets")
    summary = models.TextField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="open")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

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
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"[{self.role}] {self.content[:40]}"
