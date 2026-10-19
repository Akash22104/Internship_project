import json
import sys
import tempfile
from types import ModuleType
from pathlib import Path
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import SimpleTestCase, TestCase

from agents import semantic_cache
from agents import general_assistant_agent
from config import SEMANTIC_CACHE_TTL_SECONDS
from .models import Conversation, KnowledgeDocument, Ticket


User = get_user_model()


def grant_permission(user, codename: str):
    user.user_permissions.add(Permission.objects.get(content_type__app_label="chat", codename=codename))


class AuthenticationTests(TestCase):
    def test_index_redirects_anonymous_users_to_login(self):
        response = self.client.get("/")

        self.assertRedirects(response, "/accounts/login/?next=/")

    def test_login_page_includes_face_image_field(self):
        response = self.client.get("/accounts/login/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="face-image"')
        self.assertContains(response, "Staff status")

    def test_face_login_rejects_invalid_capture(self):
        response = self.client.post(
            "/accounts/face-login/",
            {"username": "employee", "face_image": "not-an-image"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("camera", response.json()["error"].lower())


class ChatFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="employee", password="strong-password")
        self.client.force_login(self.user)

    def test_user_cannot_read_another_users_conversation(self):
        another_user = User.objects.create_user(username="other", password="strong-password")
        conversation = Conversation.objects.create(user=another_user, title="Private chat")

        response = self.client.get(f"/conversations/{conversation.pk}/")

        self.assertEqual(response.status_code, 404)

    def test_successful_streamed_answer_is_saved(self):
        ask_stream = Mock(
            return_value=iter(
                [
                    {"type": "routing", "route": ["general_assistant"]},
                    {
                        "type": "done",
                        "final_answer": "Hello!",
                        "confidence": {"score": 0.82, "label": "high"},
                    },
                ]
            )
        )
        orchestrator = ModuleType("agents.orchestrator")
        orchestrator.ask_stream = ask_stream

        with patch("chat.views.GROQ_API_KEY", "test-key"), patch.dict(
            sys.modules, {"agents.orchestrator": orchestrator}
        ):
            response = self.client.post(
                "/ask/",
                data=json.dumps({"question": "Hello"}),
                content_type="application/json",
            )
            events = [json.loads(line) for line in b"".join(response.streaming_content).splitlines()]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(events[-1]["type"], "saved")
        conversation = Conversation.objects.get(pk=events[-1]["conversation_id"])
        self.assertEqual(conversation.user, self.user)
        self.assertEqual(
            list(conversation.messages.values_list("role", "content")),
            [("user", "Hello"), ("assistant", "Hello!")],
        )
        assistant = conversation.messages.get(role="assistant")
        self.assertEqual(assistant.evidence_score, 0.82)
        self.assertEqual(assistant.evidence_label, "high")
        ask_stream.assert_called_once_with("Hello", history=[], cache_scope=f"user:{self.user.pk}")

    def test_non_staff_cannot_access_operational_endpoints(self):
        responses = [
            self.client.get("/analytics/"),
            self.client.get("/kb/hr_policy/"),
            self.client.post("/upload/"),
            self.client.post("/add-text/", data="{}", content_type="application/json"),
            self.client.post("/kb-delete/", data="{}", content_type="application/json"),
        ]

        for response in responses:
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()["error"], "You do not have permission for this action.")

    def test_staff_can_view_operational_pages_and_controls(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        grant_permission(self.user, "manage_knowledge_base")
        grant_permission(self.user, "view_organization_analytics")

        response = self.client.get("/")
        self.assertContains(response, "Upload document")
        self.assertContains(response, "Add policy/data")
        self.assertContains(response, "Analytics")
        self.assertEqual(self.client.get("/analytics/").status_code, 200)

    def test_staff_can_add_and_index_manual_policy_text(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        grant_permission(self.user, "manage_knowledge_base")
        refresh = Mock()
        orchestrator = ModuleType("agents.orchestrator")
        orchestrator.AGENT_REGISTRY = {"hr_policy": (type("Agent", (), {"refresh": refresh})(), "")}

        with tempfile.TemporaryDirectory() as temp_dir, patch("chat.views.DATA_DIR", Path(temp_dir)), patch(
            "ingestion.upload.index_file", return_value=2
        ) as index_file, patch.dict(sys.modules, {"agents.orchestrator": orchestrator}):
            response = self.client.post(
                "/add-text/",
                data=json.dumps(
                    {
                        "domain": "hr_policy",
                        "title": "onboarding-policy",
                        "content": "New hires receive access instructions on their first day.",
                    }
                ),
                content_type="application/json",
            )

            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["chunks_added"], 2)
            source = Path(temp_dir) / "hr_policy" / "uploads" / "manual-onboarding-policy.md"
            self.assertTrue(source.exists())
            self.assertIn("New hires receive access instructions", source.read_text())
            index_file.assert_called_once()
            refresh.assert_called_once()
            document = KnowledgeDocument.objects.get(domain="hr_policy", source="manual-onboarding-policy.md")
            self.assertEqual(document.version, 1)
            self.assertEqual(document.source_type, "manual")

    def test_ticket_is_created_only_after_confirmation_and_is_idempotent(self):
        payload = {"summary": "Monitor flickers after wake.", "priority": "high", "idempotency_key": "ticket-confirmation-0001"}

        first = self.client.post("/tickets/confirm/", data=json.dumps(payload), content_type="application/json")
        second = self.client.post("/tickets/confirm/", data=json.dumps(payload), content_type="application/json")

        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.json()["created"])
        self.assertEqual(second.status_code, 200)
        self.assertFalse(second.json()["created"])
        self.assertEqual(Ticket.objects.count(), 1)
        self.assertEqual(Ticket.objects.get().priority, "high")

    def test_ticket_request_stream_requires_confirmation(self):
        ask_stream = Mock(
            return_value=iter(
                [
                    {"type": "routing", "route": ["it_ticket"]},
                    {"type": "ticket_request", "summary": "Keyboard is broken."},
                ]
            )
        )
        orchestrator = ModuleType("agents.orchestrator")
        orchestrator.ask_stream = ask_stream

        with patch("chat.views.GROQ_API_KEY", "test-key"), patch.dict(sys.modules, {"agents.orchestrator": orchestrator}):
            response = self.client.post("/ask/", data=json.dumps({"question": "Create a ticket"}), content_type="application/json")
            events = [json.loads(line) for line in b"".join(response.streaming_content).splitlines()]

        self.assertTrue(any(event["type"] == "ticket_confirmation" for event in events))
        self.assertEqual(Ticket.objects.count(), 0)

    def test_ask_rate_limit_returns_retry_header(self):
        with patch("chat.views.GROQ_API_KEY", "test-key"), patch("chat.views.is_limited", return_value=(True, 42)):
            response = self.client.post("/ask/", data=json.dumps({"question": "Hello"}), content_type="application/json")

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response["Retry-After"], "42")

    def test_ticket_management_requires_explicit_permission(self):
        ticket = Ticket.objects.create(user=self.user, summary="VPN is unavailable.")

        self.assertEqual(self.client.get("/tickets/").status_code, 403)
        grant_permission(self.user, "manage_tickets")
        self.assertEqual(self.client.get("/tickets/").status_code, 200)

        response = self.client.post(
            f"/tickets/{ticket.pk}/",
            data=json.dumps({"status": "in_progress", "priority": "urgent", "comment": "Investigating."}),
            content_type="application/json",
        )
        ticket.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ticket.status, "in_progress")
        self.assertEqual(ticket.priority, "urgent")
        self.assertEqual(ticket.comments.count(), 1)


class SemanticCacheTests(SimpleTestCase):
    def setUp(self):
        semantic_cache.clear()

    def tearDown(self):
        semantic_cache.clear()

    def test_cache_entry_is_not_visible_outside_its_user_scope(self):
        semantic_cache.store([1.0, 0.0], "Leave policy", ["hr_policy"], "Answer", [], scope="user:1")

        self.assertIsNone(semantic_cache.lookup([1.0, 0.0], scope="user:2"))
        self.assertEqual(semantic_cache.lookup([1.0, 0.0], scope="user:1")["answer"], "Answer")

    def test_cache_entry_expires(self):
        with patch("agents.semantic_cache.time.time", return_value=100.0):
            semantic_cache.store([1.0, 0.0], "Leave policy", ["hr_policy"], "Answer", [], scope="user:1")

        with patch("agents.semantic_cache.time.time", return_value=100.0 + SEMANTIC_CACHE_TTL_SECONDS + 1):
            self.assertIsNone(semantic_cache.lookup([1.0, 0.0], scope="user:1"))


class GroundingTests(SimpleTestCase):
    def test_fallback_agent_returns_clearly_labeled_generic_answer(self):
        generic_answer = "General information — not company policy: Paris is France's capital."
        llm = Mock()
        llm.invoke.return_value.content = generic_answer
        llm.stream.return_value = [Mock(content=generic_answer)]

        with patch.object(general_assistant_agent, "_llm", llm):
            result = general_assistant_agent.answer("What is the capital of France?")
            events = list(general_assistant_agent.stream("What is the capital of France?"))

        self.assertEqual(result.answer, generic_answer)
        self.assertEqual(result.sources, [])
        self.assertEqual(events, [{"sources": [], "chunks": []}, {"delta": generic_answer}])
