import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def assign_ticket_idempotency_keys(apps, schema_editor):
    Ticket = apps.get_model("chat", "Ticket")
    for ticket in Ticket.objects.filter(idempotency_key__isnull=True):
        ticket.idempotency_key = uuid.uuid4().hex
        ticket.save(update_fields=["idempotency_key"])


class Migration(migrations.Migration):
    dependencies = [
        ("chat", "0004_message_evidence"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="conversation",
            options={
                "ordering": ["-updated_at"],
                "permissions": [("view_organization_analytics", "Can view organization-wide analytics")],
            },
        ),
        migrations.AlterModelOptions(
            name="message",
            options={"ordering": ["created_at"], "permissions": [("manage_knowledge_base", "Can manage the knowledge base")]},
        ),
        migrations.AlterModelOptions(
            name="ticket",
            options={"ordering": ["-created_at"], "permissions": [("manage_tickets", "Can manage support tickets")]},
        ),
        migrations.AddField(
            model_name="message",
            name="feedback_note",
            field=models.CharField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name="ticket",
            name="assigned_to",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="assigned_tickets",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="ticket",
            name="idempotency_key",
            field=models.CharField(blank=True, max_length=64, null=True),
        ),
        migrations.RunPython(assign_ticket_idempotency_keys, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="ticket",
            name="idempotency_key",
            field=models.CharField(default=uuid.uuid4, editable=False, max_length=64, unique=True),
        ),
        migrations.AddField(
            model_name="ticket",
            name="priority",
            field=models.CharField(
                choices=[("low", "Low"), ("normal", "Normal"), ("high", "High"), ("urgent", "Urgent")],
                default="normal",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="ticket",
            name="updated_at",
            field=models.DateTimeField(auto_now=True, default=timezone.now),
            preserve_default=False,
        ),
        migrations.AlterField(
            model_name="ticket",
            name="status",
            field=models.CharField(
                choices=[("open", "Open"), ("in_progress", "In progress"), ("resolved", "Resolved"), ("closed", "Closed")],
                default="open",
                max_length=15,
            ),
        ),
        migrations.CreateModel(
            name="AuditEvent",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_type", models.CharField(max_length=64)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="TicketComment",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("body", models.TextField(max_length=2000)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("author", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="ticket_comments", to=settings.AUTH_USER_MODEL)),
                ("ticket", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="comments", to="chat.ticket")),
            ],
            options={"ordering": ["created_at"]},
        ),
        migrations.CreateModel(
            name="KnowledgeDocument",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("domain", models.CharField(choices=[("hr_policy", "HR policy"), ("it_helpdesk", "IT helpdesk"), ("tech_docs", "Technical docs"), ("project_knowledge", "Project knowledge")], max_length=32)),
                ("source", models.CharField(max_length=255)),
                ("content_sha256", models.CharField(max_length=64)),
                ("version", models.PositiveIntegerField(default=1)),
                ("source_type", models.CharField(choices=[("upload", "Upload"), ("manual", "Manual")], max_length=16)),
                ("reviewed_at", models.DateTimeField(auto_now=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("uploaded_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="knowledge_documents", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["domain", "source"],
                "constraints": [models.UniqueConstraint(fields=("domain", "source"), name="unique_knowledge_source")],
            },
        ),
    ]
