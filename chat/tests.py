import json
import sys
import tempfile
from types import ModuleType
from pathlib import Path
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings

from agents import semantic_cache
from agents import general_assistant_agent
from config import SEMANTIC_CACHE_TTL_SECONDS
from .models import (
    Conversation,
    KnowledgeDocument,
    KnowledgeIngestionJob,
    Message,
    SupportAction,
    Ticket,
)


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
        self.assertContains(response, "What this person can do")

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

    def test_staff_can_add_manual_policy_text_to_ingestion_queue(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        grant_permission(self.user, "manage_knowledge_base")
        with tempfile.TemporaryDirectory() as media_dir, override_settings(MEDIA_ROOT=Path(media_dir)):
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

            self.assertEqual(response.status_code, 202)
            job = KnowledgeIngestionJob.objects.get(pk=response.json()["job_id"])
            self.assertEqual(job.status, "queued")
            self.assertEqual(job.domain, "hr_policy")
            self.assertEqual(job.source_name, "manual-onboarding-policy.md")
            self.assertIn("New hires receive access instructions", job.file.read().decode("utf-8"))
            self.assertFalse(KnowledgeDocument.objects.filter(domain="hr_policy").exists())

    def test_ticket_is_created_only_after_confirmation_and_is_idempotent(self):
        payload = {"summary": "Monitor flickers after wake.", "priority": "high", "idempotency_key": "ticket-confirmation-0001"}

        triage = {
            "category": "hardware",
            "recommended_priority": "normal",
            "confidence": 0.91,
            "reason": "Single device display issue.",
            "details": {"affected_service": "monitor", "symptoms": "Flickers after wake", "impact": "one employee"},
            "suggested_resolution": "",
        }
        with patch("chat.triage.triage_ticket", return_value=triage):
            first = self.client.post("/tickets/confirm/", data=json.dumps(payload), content_type="application/json")
            second = self.client.post("/tickets/confirm/", data=json.dumps(payload), content_type="application/json")

        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.json()["created"])
        self.assertEqual(second.status_code, 200)
        self.assertFalse(second.json()["created"])
        self.assertEqual(Ticket.objects.count(), 1)
        self.assertEqual(Ticket.objects.get().priority, "high")
        self.assertEqual(Ticket.objects.get().category, "hardware")
        self.assertEqual(Ticket.objects.get().recommended_priority, "normal")
        self.assertEqual(SupportAction.objects.get().status, "pending")

    def test_ai_priority_recommendation_requires_separate_staff_approval(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        grant_permission(self.user, "manage_tickets")
        ticket = Ticket.objects.create(user=self.user, summary="VPN unavailable", priority="normal")
        action = SupportAction.objects.create(
            ticket=ticket,
            action_type="priority",
            proposed_value="high",
            rationale="The reported access outage blocks work.",
            requested_by=self.user,
        )
        payload = json.dumps({"decision": "approve"})

        self.assertEqual(
            self.client.post(f"/ticket-actions/{action.pk}/decision/", data=payload, content_type="application/json").status_code,
            403,
        )
        approver = User.objects.create_user(username="support", password="strong-password", is_staff=True)
        grant_permission(approver, "manage_tickets")
        self.client.force_login(approver)
        response = self.client.post(
            f"/ticket-actions/{action.pk}/decision/", data=payload, content_type="application/json"
        )

        ticket.refresh_from_db()
        action.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(action.status, "approved")
        self.assertEqual(ticket.priority, "high")

    def test_negative_feedback_enters_review_queue(self):
        conversation = Conversation.objects.create(user=self.user, title="Question")
        message = Message.objects.create(conversation=conversation, role="assistant", content="Answer")

        response = self.client.post(
            "/feedback/",
            data=json.dumps({"message_id": message.pk, "value": -1, "note": "Wrong source"}),
            content_type="application/json",
        )

        message.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(message.feedback_review_status, "pending")
        self.assertEqual(message.feedback_note, "Wrong source")

    def test_staff_upload_is_queued_for_background_indexing(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        grant_permission(self.user, "manage_knowledge_base")
        upload = SimpleUploadedFile("vpn-guide.txt", b"Restart the VPN client and sign in again.", content_type="text/plain")

        response = self.client.post("/upload/", {"domain": "it_helpdesk", "file": upload})

        self.assertEqual(response.status_code, 202)
        job = KnowledgeIngestionJob.objects.get(pk=response.json()["job_id"])
        self.assertEqual(job.status, "queued")
        self.assertEqual(job.source_name, "vpn-guide.txt")
        self.assertEqual(job.file.read(), b"Restart the VPN client and sign in again.")

    def test_knowledge_worker_indexes_and_completes_queued_job(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        with tempfile.TemporaryDirectory() as media_dir, tempfile.TemporaryDirectory() as data_dir:
            with override_settings(MEDIA_ROOT=Path(media_dir)):
                job = KnowledgeIngestionJob.objects.create(
                    domain="it_helpdesk",
                    source_name="vpn-guide.md",
                    source_type="manual",
                    created_by=self.user,
                )
                job.file.save("vpn-guide.md", ContentFile(b"# VPN\nRestart the client."), save=True)
                refresh = Mock()
                fake_orchestrator = ModuleType("agents.orchestrator")
                fake_orchestrator.AGENT_REGISTRY = {"it_helpdesk": (type("Agent", (), {"refresh": refresh})(), "")}
                with patch("chat.knowledge_jobs.DATA_DIR", Path(data_dir)), patch(
                    "ingestion.upload.index_file", return_value=2
                ) as index_file, patch.object(semantic_cache, "clear") as clear_cache, patch.dict(
                    sys.modules, {"agents.orchestrator": fake_orchestrator}
                ):
                    from chat.knowledge_jobs import process_next_job

                    processed_id = process_next_job()

                job.refresh_from_db()
                self.assertEqual(processed_id, job.pk)
                self.assertEqual(job.status, "completed")
                self.assertEqual(job.chunks_added, 2)
                self.assertEqual(job.document_version, 1)
                self.assertTrue((Path(data_dir) / "it_helpdesk" / "uploads" / "vpn-guide.md").exists())
                index_file.assert_called_once()
                refresh.assert_called_once()
                clear_cache.assert_called_once()
                self.assertTrue(KnowledgeDocument.objects.filter(source="vpn-guide.md", version=1).exists())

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


class TicketTriageTests(SimpleTestCase):
    def test_fallback_triage_handles_provider_unavailable(self):
        from .triage import triage_ticket

        with patch("chat.triage.GROQ_API_KEY", None):
            result = triage_ticket("The VPN outage is blocking access for everyone.")

        self.assertEqual(result["category"], "network")
        self.assertEqual(result["recommended_priority"], "high")
        self.assertIn("blocking access", result["details"]["symptoms"])
        self.assertEqual(result["suggested_resolution"], "")

    def test_empty_summary_stays_safe(self):
        from .triage import triage_ticket

        with patch("chat.triage.GROQ_API_KEY", None):
            result = triage_ticket("   ")

        self.assertEqual(result["category"], "other")
        self.assertEqual(result["recommended_priority"], "normal")
        self.assertEqual(result["confidence"], 0.0)
        self.assertIn("manual review", result["reason"].lower())


class TicketTriageModelReplyTests(SimpleTestCase):
    """The triage model's reply is parsed tolerantly; bad replies fall back to keyword triage."""

    def _triage(self, reply=None, error=None, summary="My laptop screen flickers constantly."):
        from .triage import triage_ticket

        llm = Mock()
        if error:
            llm.invoke.side_effect = error
        else:
            llm.invoke.return_value.content = reply
        helpdesk = ModuleType("agents.it_helpdesk_agent")
        helpdesk.answer = Mock(return_value=Mock(answer="Restart the display driver.", sources=[]))

        import agents

        with patch("chat.triage.GROQ_API_KEY", "test-key"), patch(
            "chat.triage.get_llm", return_value=llm
        ), patch.dict(sys.modules, {"agents.it_helpdesk_agent": helpdesk}), patch.object(
            agents, "it_helpdesk_agent", helpdesk, create=True
        ):
            return triage_ticket(summary)

    def test_fenced_json_reply_is_used(self):
        reply = (
            "Here is the classification:\n```json\n"
            '{"category": "hardware", "priority": "high", "confidence": 0.9, "reason": "Screen fault.",'
            ' "details": {"affected_service": "laptop", "symptoms": "flicker", "impact": "cannot work"}}\n```'
        )
        result = self._triage(reply)

        self.assertEqual(result["category"], "hardware")
        self.assertEqual(result["recommended_priority"], "high")
        self.assertEqual(result["confidence"], 0.9)
        self.assertEqual(result["reason"], "Screen fault.")
        self.assertEqual(result["details"]["impact"], "cannot work")

    def test_labels_are_normalised_and_bad_confidence_keeps_labels(self):
        result = self._triage('{"category": " Network ", "priority": "URGENT", "confidence": "very"}')

        self.assertEqual(result["category"], "network")
        self.assertEqual(result["recommended_priority"], "urgent")
        self.assertEqual(result["confidence"], 0.35)

    def test_invalid_category_falls_back_to_keywords(self):
        with self.assertLogs("chat.triage", level="WARNING") as logs:
            result = self._triage('{"category": "printers", "priority": "high", "confidence": 0.8}')

        self.assertEqual(result["category"], "hardware")  # keyword fallback: "laptop"
        self.assertEqual(result["reason"], "Keyword-based fallback triage; please review.")
        self.assertIn("invalid category", logs.output[0])

    def test_non_json_reply_falls_back_and_is_logged(self):
        with self.assertLogs("chat.triage", level="WARNING") as logs:
            result = self._triage("Sorry, I can't classify that.")

        self.assertEqual(result["category"], "hardware")
        self.assertIn("no JSON object", logs.output[0])

    def test_provider_error_falls_back_and_is_logged(self):
        with self.assertLogs("chat.triage", level="WARNING") as logs:
            result = self._triage(error=RuntimeError("provider down"))

        self.assertEqual(result["category"], "hardware")
        self.assertEqual(result["confidence"], 0.35)
        self.assertIn("model call failed", logs.output[0])

    def test_runbook_only_included_when_grounded_in_a_source(self):
        result = self._triage('{"category": "hardware", "priority": "normal", "confidence": 0.7}')

        self.assertEqual(result["suggested_resolution"], "")  # helpdesk agent returned no sources


class LlmJsonParsingTests(SimpleTestCase):
    def test_extracts_plain_fenced_and_embedded_objects(self):
        from agents.llm_parsing import extract_json_object

        self.assertEqual(extract_json_object('{"a": 1}'), {"a": 1})
        self.assertEqual(extract_json_object('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(extract_json_object('```\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(extract_json_object('Sure! {"a": {"b": 2}} Hope that helps {:)}'), {"a": {"b": 2}})

    def test_returns_none_without_an_object(self):
        from agents.llm_parsing import extract_json_object

        for reply in ("no json here", "[1, 2, 3]", "{broken", "", None):
            self.assertIsNone(extract_json_object(reply), reply)


class RouteDecisionParsingTests(SimpleTestCase):
    AGENTS = {"hr_policy": None, "it_helpdesk": None, "general_assistant": None, "it_ticket": None}

    def _parse(self, reply, question="original question"):
        from agents.llm_parsing import parse_route_decision

        return parse_route_decision(reply, question, self.AGENTS, "general_assistant", exclusive_agent="it_ticket")

    def test_valid_reply_gives_rewritten_question_and_route(self):
        reply = '```json\n{"question": "\\"How many leave days do I get?\\"", "agents": ["hr_policy", "it_helpdesk"]}\n```'
        self.assertEqual(self._parse(reply), ("How many leave days do I get?", ["hr_policy", "it_helpdesk"]))

    def test_unknown_duplicate_and_malformed_agents_are_dropped(self):
        reply = '{"question": "q", "agents": ["hr_policy", "finance", {"name": "x"}, ["y"], "hr_policy"]}'
        self.assertEqual(self._parse(reply), ("q", ["hr_policy"]))

    def test_single_agent_string_is_accepted(self):
        self.assertEqual(self._parse('{"agents": "it_helpdesk"}'), ("original question", ["it_helpdesk"]))

    def test_garbage_falls_back_to_general_assistant_and_original_question(self):
        for reply in ("I think HR should answer this.", '{"question": 42, "agents": null}', '{"agents": []}'):
            self.assertEqual(self._parse(reply), ("original question", ["general_assistant"]), reply)

    def test_ticket_route_is_exclusive(self):
        self.assertEqual(
            self._parse('{"question": "Raise a ticket", "agents": ["it_helpdesk", "it_ticket"]}'),
            ("Raise a ticket", ["it_ticket"]),
        )


class ContextExpansionTests(SimpleTestCase):
    """Child hits become LLM context: small parents whole, large parents as merged windows."""

    def _expand(self, hits, parents, window=10, full_threshold=50):
        from langchain_core.documents import Document

        from agents import rag_base

        scored = [(Document(page_content=text, metadata=meta), prob) for text, meta, prob in hits]
        with patch.object(rag_base, "WINDOW_CHARS", window), patch.object(rag_base, "PARENT_FULL_THRESHOLD", full_threshold):
            return rag_base._expand_to_context(scored, parents)

    def test_small_parent_is_sent_whole_once_with_best_score(self):
        parents = {"p1": {"source": "leave.md", "text": "Short leave policy text."}}
        hits = [
            ("leave", {"parent_id": "p1", "start": 6, "end": 11}, 0.6),
            ("policy", {"parent_id": "p1", "start": 12, "end": 18}, 0.9),
        ]
        self.assertEqual(
            self._expand(hits, parents), [{"source": "leave.md", "text": "Short leave policy text.", "score": 0.9}]
        )

    def test_large_parent_overlapping_windows_merge_and_distant_ones_are_joined(self):
        text = "".join(chr(ord("a") + i % 26) for i in range(200))
        parents = {"p1": {"source": "vpn.md", "text": text}}
        hits = [
            ("x", {"parent_id": "p1", "start": 20, "end": 25}, 0.8),
            ("x", {"parent_id": "p1", "start": 30, "end": 35}, 0.7),  # overlaps the first window
            ("x", {"parent_id": "p1", "start": 150, "end": 155}, 0.5),  # far away
        ]
        (unit,) = self._expand(hits, parents)

        self.assertEqual(unit["text"], f"{text[10:45]} [...] {text[140:165]}")
        self.assertEqual(unit["score"], 0.8)

    def test_windows_are_clamped_to_parent_bounds(self):
        text = "x" * 60 + "END"
        parents = {"p1": {"source": "a.md", "text": text}}
        (unit,) = self._expand([("x", {"parent_id": "p1", "start": 0, "end": 2}, 0.5),
                                ("E", {"parent_id": "p1", "start": 60, "end": 63}, 0.5)], parents)
        self.assertEqual(unit["text"], f"{text[0:12]} [...] {text[50:63]}")

    def test_legacy_chunks_pass_through_and_results_sort_by_score(self):
        parents = {"p1": {"source": "a.md", "text": "Parent text."}}
        hits = [
            ("legacy chunk", {"source": "old.md"}, 0.95),
            ("Parent", {"parent_id": "p1", "start": 0, "end": 6}, 0.4),
            ("orphan", {"parent_id": "missing", "source": "gone.md"}, None),
        ]
        self.assertEqual(
            self._expand(hits, parents),
            [
                {"source": "old.md", "text": "legacy chunk", "score": 0.95},
                {"source": "a.md", "text": "Parent text.", "score": 0.4},
                {"source": "gone.md", "text": "orphan"},
            ],
        )


JPEG_CAPTURE = "data:image/jpeg;base64," + __import__("base64").b64encode(b"\xff\xd8\xff" + b"0" * 64).decode()


class FaceLoginTests(TestCase):
    """Face-only sign-in: the capture alone identifies the account."""

    def setUp(self):
        from . import face_auth
        from .models import FaceProfile

        from django.core.cache import cache

        cache.clear()  # rate-limit counters must not leak between tests
        self.media_dir = tempfile.TemporaryDirectory()
        self.media = override_settings(MEDIA_ROOT=Path(self.media_dir.name))
        self.media.enable()
        face_auth._reference_cache.clear()
        self.alice = User.objects.create_user(username="alice", password="strong-password")
        self.bob = User.objects.create_user(username="bob", password="strong-password")
        for user, vector in ((self.alice, [1.0, 0.0, 0.0]), (self.bob, [0.0, 1.0, 0.0])):
            profile = FaceProfile.objects.create(user=user, reference_image=ContentFile(b"\xff\xd8\xff", name="face.jpg"))
            face_auth.remember_reference(profile, vector)

    def tearDown(self):
        from . import face_auth

        face_auth._reference_cache.clear()
        self.media.disable()
        self.media_dir.cleanup()

    def _login(self, probe_embedding=None, error=None):
        from . import face_auth

        side_effect = face_auth.FaceError(error) if error else None
        with patch("chat.face_auth.embed_bytes", return_value=probe_embedding, side_effect=side_effect):
            return self.client.post("/accounts/face-login/", {"face_image": JPEG_CAPTURE})

    def test_face_alone_signs_in_the_matching_account(self):
        response = self._login([0.02, 1.0, 0.0])

        self.assertEqual(response.status_code, 200)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.bob.pk)

    def test_unknown_face_is_rejected(self):
        response = self._login([0.0, 0.0, 1.0])

        self.assertEqual(response.status_code, 401)
        self.assertIn("doesn't match", response.json()["error"])
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_face_close_to_two_accounts_is_rejected(self):
        response = self._login([1.0, 1.0, 0.0])  # equally far from alice and bob

        self.assertEqual(response.status_code, 401)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_inactive_account_cannot_sign_in_by_face(self):
        self.bob.is_active = False
        self.bob.save(update_fields=["is_active"])

        response = self._login([0.0, 1.0, 0.0])

        self.assertEqual(response.status_code, 401)

    def test_capture_without_a_face_reports_the_reason(self):
        response = self._login(error="No face was detected.")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "No face was detected.")

    def test_existing_user_can_enroll_face_id(self):
        carol = User.objects.create_user(username="carol", password="strong-password")
        self.client.force_login(carol)
        with patch("chat.face_auth.embed_bytes", return_value=[0.0, 0.0, 1.0]):
            response = self.client.post("/accounts/face-setup/", {"face_image": JPEG_CAPTURE})

        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertTrue(hasattr(User.objects.get(pk=carol.pk), "face_profile"))

        self.client.logout()
        self.assertEqual(self._login([0.0, 0.0, 1.0]).status_code, 200)
        self.assertEqual(int(self.client.session["_auth_user_id"]), carol.pk)

    def test_face_already_on_another_account_cannot_be_enrolled(self):
        carol = User.objects.create_user(username="carol", password="strong-password")
        self.client.force_login(carol)
        with patch("chat.face_auth.embed_bytes", return_value=[1.0, 0.01, 0.0]):  # alice's face
            response = self.client.post("/accounts/face-setup/", {"face_image": JPEG_CAPTURE})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already enrolled for another account")
        self.assertFalse(hasattr(User.objects.get(pk=carol.pk), "face_profile"))


class FaceDetectorTests(TestCase):
    """Runs the real detector (no mocks), so a broken OpenCV install fails the suite."""

    def _blank_image(self):
        import cv2
        import numpy as np

        return cv2.imencode(".jpg", np.full((480, 640, 3), 128, "uint8"))[1].tobytes()

    def test_photo_without_a_face_is_reported_as_such(self):
        from . import face_auth

        with self.assertRaisesMessage(face_auth.FaceError, "No face was detected"):
            face_auth.embed_bytes(self._blank_image())

    def test_setup_fault_is_not_reported_as_a_missing_face(self):
        from . import face_auth

        fault = ValueError("Confirm that opencv is installed on your environment!")
        with patch("deepface.DeepFace.represent", side_effect=fault), self.assertRaises(ValueError) as caught:
            face_auth.embed_image("photo.jpg")
        self.assertNotIsInstance(caught.exception, face_auth.FaceError)


class FaceEnrollFromLoginPageTests(TestCase):
    """The login page's Enroll Face ID tab: password once, then the face is saved."""

    def setUp(self):
        from django.core.cache import cache

        from . import face_auth
        from .models import FaceProfile

        cache.clear()
        face_auth._reference_cache.clear()
        self.media_dir = tempfile.TemporaryDirectory()
        self.media = override_settings(MEDIA_ROOT=Path(self.media_dir.name))
        self.media.enable()
        self.user = User.objects.create_user(username="akash", password="strong-password")
        other = User.objects.create_user(username="lokesh", password="strong-password")
        profile = FaceProfile.objects.create(user=other, reference_image=ContentFile(b"\xff\xd8\xff", name="face.jpg"))
        face_auth.remember_reference(profile, [1.0, 0.0, 0.0])

    def tearDown(self):
        from . import face_auth

        face_auth._reference_cache.clear()
        self.media.disable()
        self.media_dir.cleanup()

    def _enroll(self, password, embedding):
        with patch("chat.face_auth.embed_bytes", return_value=embedding) as embed:
            response = self.client.post(
                "/accounts/face-enroll/",
                {"username": "akash", "password": password, "face_image": JPEG_CAPTURE},
            )
        return response, embed

    def test_login_page_offers_enroll_tab(self):
        response = self.client.get("/accounts/login/")

        self.assertContains(response, 'data-auth-tab="enroll"')
        self.assertContains(response, "/accounts/face-enroll/")

    def test_wrong_password_enrolls_nothing(self):
        response, embed = self._enroll("wrong-password", [0.0, 1.0, 0.0])

        self.assertEqual(response.status_code, 401)
        embed.assert_not_called()
        self.assertFalse(hasattr(User.objects.get(pk=self.user.pk), "face_profile"))

    def test_correct_password_enrolls_face_and_signs_in(self):
        response, _ = self._enroll("strong-password", [0.0, 1.0, 0.0])

        self.assertEqual(response.status_code, 200)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)
        self.client.logout()

        with patch("chat.face_auth.embed_bytes", return_value=[0.0, 1.0, 0.0]):
            login = self.client.post("/accounts/face-login/", {"face_image": JPEG_CAPTURE})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_face_of_another_account_is_refused(self):
        response, _ = self._enroll("strong-password", [1.0, 0.02, 0.0])  # lokesh's face

        self.assertEqual(response.status_code, 400)
        self.assertIn("already enrolled", response.json()["error"])
        self.assertNotIn("_auth_user_id", self.client.session)


class AskEndpointHardeningTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="employee", password="strong-password")
        self.client.force_login(self.user)

    def _ask(self, question, ask_stream):
        orchestrator = ModuleType("agents.orchestrator")
        orchestrator.ask_stream = ask_stream
        with patch("chat.views.GROQ_API_KEY", "test-key"), patch.dict(sys.modules, {"agents.orchestrator": orchestrator}):
            response = self.client.post("/ask/", data=json.dumps({"question": question}), content_type="application/json")
            body = b"".join(response.streaming_content) if response.streaming else response.content
        return response, body

    def test_overlong_question_is_rejected_before_any_model_call(self):
        from config import MAX_QUESTION_CHARS

        ask_stream = Mock()
        response, _ = self._ask("x" * (MAX_QUESTION_CHARS + 1), ask_stream)

        self.assertEqual(response.status_code, 400)
        ask_stream.assert_not_called()

    def test_stream_error_details_stay_on_the_server(self):
        def failing_stream(*args, **kwargs):
            raise RuntimeError("upstream 500 from api.groq.internal key=sk-secret")
            yield  # pragma: no cover - makes this a generator

        with self.assertLogs("chat.views", level="ERROR") as logs:
            _, body = self._ask("Hello", failing_stream)

        event = json.loads(body.splitlines()[-1])
        self.assertEqual(event["type"], "error")
        self.assertNotIn("sk-secret", event["error"])
        self.assertNotIn("groq", event["error"].lower())
        self.assertIn("sk-secret", "\n".join(logs.output))


class KnowledgeVersionTests(SimpleTestCase):
    """Writes in one process must reach the indexes and answer cache of every other process."""

    def setUp(self):
        self.chroma_dir = tempfile.TemporaryDirectory()
        self.patch_dir = patch("ingestion.kb_version.CHROMA_DIR", Path(self.chroma_dir.name))
        self.patch_dir.start()
        semantic_cache.clear()

    def tearDown(self):
        semantic_cache.clear()
        self.patch_dir.stop()
        self.chroma_dir.cleanup()

    def test_retriever_reloads_indexes_after_another_process_writes(self):
        from agents.rag_base import HybridRetriever
        from ingestion import kb_version

        filler = ["printer toner order", "holiday calendar", "badge access request"]
        contents = [["old vpn guide", *filler]]

        def factory():
            store = Mock()
            texts = list(contents[-1])
            store.get.return_value = {"documents": texts, "metadatas": [{"source": "vpn.md"}] * len(texts)}
            store.similarity_search.return_value = []
            return store

        with patch("agents.rag_base.load_parents", return_value={}), patch(
            "agents.rag_base.SharedSystemClient.clear_system_cache"
        ) as clear_chroma_cache:
            retriever = HybridRetriever("it_helpdesk", fetch_k=4, vectordb_factory=factory)
            self.assertEqual([d.page_content for d in retriever.invoke("guide")[0]], ["old vpn guide"])

            # Simulate the ingestion worker (a different process) replacing the document.
            contents.append(["new vpn runbook", *filler])
            kb_version.bump("it_helpdesk")

            docs, _ = retriever.invoke("guide runbook")

        self.assertEqual([d.page_content for d in docs], ["new vpn runbook"])
        clear_chroma_cache.assert_called_once()

    def test_retriever_does_not_reload_when_nothing_changed(self):
        from agents.rag_base import HybridRetriever

        factory = Mock(return_value=Mock(get=Mock(return_value={"documents": [], "metadatas": []}),
                                         similarity_search=Mock(return_value=[])))
        with patch("agents.rag_base.load_parents", return_value={}):
            retriever = HybridRetriever("it_helpdesk", fetch_k=4, vectordb_factory=factory)
            retriever.invoke("vpn")
            retriever.invoke("vpn")

        factory.assert_called_once()

    def test_cached_answers_expire_when_any_knowledge_base_changes(self):
        from ingestion import kb_version

        semantic_cache.store([1.0, 0.0], "Leave policy", ["hr_policy"], "Answer", [], scope="user:1")
        self.assertIsNotNone(semantic_cache.lookup([1.0, 0.0], scope="user:1"))

        kb_version.bump("hr_policy")

        self.assertIsNone(semantic_cache.lookup([1.0, 0.0], scope="user:1"))

    def test_answer_built_before_a_change_is_not_cached_as_current(self):
        from ingestion import kb_version

        before = kb_version.snapshot()
        kb_version.bump("tech_docs")  # a document changed while the answer was being generated
        semantic_cache.store([1.0, 0.0], "Deploy steps", ["tech_docs"], "Old answer", [], scope="user:1", kb_snapshot=before)

        self.assertIsNone(semantic_cache.lookup([1.0, 0.0], scope="user:1"))


class UploadValidationTests(SimpleTestCase):
    def test_real_docx_signature_is_accepted(self):
        from ingestion.upload import validate_upload

        upload = SimpleUploadedFile("policy.docx", b"PK\x03\x04" + b"\x00" * 64)
        validate_upload(upload, ".docx")  # must not raise

    def test_non_zip_file_named_docx_is_rejected(self):
        from ingestion.upload import validate_upload

        with self.assertRaises(ValueError):
            validate_upload(SimpleUploadedFile("policy.docx", b"plain text pretending"), ".docx")


class RebuildLoaderTests(SimpleTestCase):
    def test_rebuild_loader_includes_staff_uploads(self):
        from ingestion import loaders

        with tempfile.TemporaryDirectory() as data_dir:
            domain_dir = Path(data_dir) / "hr_policy"
            (domain_dir / "uploads").mkdir(parents=True)
            (domain_dir / "leave_policy.md").write_text("# Leave\nTwelve casual leaves.", encoding="utf-8")
            (domain_dir / "uploads" / "remote_work_policy.txt").write_text("Three office days.", encoding="utf-8")
            (domain_dir / "uploads" / ".ingest-partial.txt").write_text("half-written", encoding="utf-8")
            (domain_dir / "uploads" / "notes.csv").write_text("a,b", encoding="utf-8")

            with patch.object(loaders, "DATA_DIR", Path(data_dir)):
                sources = [doc.metadata["source"] for doc in loaders.load_hr_policy()]

        self.assertEqual(sources, ["leave_policy.md", "remote_work_policy.txt"])


class RelevanceGateTests(SimpleTestCase):
    def _gate(self, raw_scores, fallback_k):
        from langchain_core.documents import Document

        from agents import rag_base

        docs = [Document(page_content=f"chunk {i}") for i in range(len(raw_scores))]
        reranker = Mock()
        reranker.predict.return_value = raw_scores
        with patch.object(rag_base, "get_reranker", return_value=reranker), patch.object(
            rag_base, "GATE_FALLBACK_K", fallback_k
        ):
            return [(doc.page_content, round(prob, 3)) for doc, prob in rag_base._rerank_and_gate("q", docs)]

    def test_confident_chunks_pass_without_fallback(self):
        kept = self._gate([4.0, -6.0, 3.0], fallback_k=2)
        self.assertEqual([text for text, _ in kept], ["chunk 0", "chunk 2"])

    def test_low_scores_fall_back_to_top_candidates_with_their_scores(self):
        kept = self._gate([-5.0, -3.0, -7.0], fallback_k=2)
        self.assertEqual([text for text, _ in kept], ["chunk 1", "chunk 0"])
        self.assertTrue(all(prob < 0.3 for _, prob in kept))

    def test_fallback_zero_restores_hard_gate(self):
        self.assertEqual(self._gate([-5.0, -3.0], fallback_k=0), [])


class RouterTopicsTests(SimpleTestCase):
    def test_topics_list_document_titles_and_headings_and_refresh_on_new_version(self):
        from ingestion import kb_topics

        parents = {
            "a": {"source": "hardware_and_byod_policy.md", "text": "# Hardware\n## Laptop Refresh\ntext\n## BYOD"},
            "b": {"source": "hardware_and_byod_policy.md", "text": "## BYOD\nmore"},
            "c": {"source": "remote_work_policy.docx", "text": "Plain text without headings."},
        }
        kb_topics._cache.clear()
        with patch.object(kb_topics, "load_parents", return_value=parents) as load, patch.object(
            kb_topics.kb_version, "read", return_value="v1"
        ) as read:
            first = kb_topics.domain_topics("it_helpdesk")
            kb_topics.domain_topics("it_helpdesk")
            read.return_value = "v2"
            kb_topics.domain_topics("it_helpdesk")

        self.assertEqual(first, "hardware and byod policy (Laptop Refresh; BYOD) | remote work policy")
        self.assertEqual(load.call_count, 2)  # cached until the knowledge-base version changes


class KnowledgeJobClaimTests(TestCase):
    def test_job_claimed_by_another_worker_is_not_processed_twice(self):
        from chat import knowledge_jobs

        user = User.objects.create_user(username="staff", password="strong-password")
        job = KnowledgeIngestionJob.objects.create(
            domain="it_helpdesk", source_name="a.md", source_type="manual", created_by=user
        )
        real_update = knowledge_jobs.KnowledgeIngestionJob.objects.filter

        # Another worker claims the job between our read and our conditional update.
        def racing_filter(*args, **kwargs):
            if kwargs.get("pk") == job.pk and kwargs.get("status") == "queued":
                KnowledgeIngestionJob.objects.filter(pk=job.pk).update(status="processing")
            return real_update(*args, **kwargs)

        with patch.object(knowledge_jobs.KnowledgeIngestionJob.objects, "filter", side_effect=racing_filter):
            self.assertIsNone(knowledge_jobs.process_next_job())


class SimpleAdminTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser("lokesh", "lokesh@company.internal", "strong-password")
        self.employee = User.objects.create_user("akash", password="strong-password")

    def test_home_shows_task_cards_and_attention_counts(self):
        Ticket.objects.create(user=self.employee, summary="VPN is down")
        self.client.force_login(self.admin_user)

        response = self.client.get("/admin/")

        self.assertContains(response, "Needs your attention")
        self.assertContains(response, "Open support tickets")
        self.assertContains(response, "Policy documents")
        self.assertContains(response, "+ Add a person")
        self.assertNotContains(response, "Recent actions")

    def test_limited_staff_sees_only_their_sections(self):
        staff = User.objects.create_user("support", password="strong-password", is_staff=True)
        staff.user_permissions.add(Permission.objects.get(content_type__app_label="chat", codename="view_ticket"))
        self.client.force_login(staff)

        response = self.client.get("/admin/")

        self.assertContains(response, "Support tickets")
        self.assertNotContains(response, "People and access")
        self.assertNotContains(response, "Policy documents")

    def test_access_checkboxes_grant_and_remove_permissions(self):
        self.client.force_login(self.admin_user)
        url = f"/admin/auth/user/{self.employee.pk}/change/"
        form = {
            "username": "akash", "first_name": "", "last_name": "", "email": "",
            "is_active": "on", "can_upload_policies": "on",
            "last_login_0": "", "last_login_1": "", "date_joined_0": "2026-11-01", "date_joined_1": "10:00:00",
        }

        response = self.client.post(url, form)
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["adminform"].form.errors)
        self.employee = User.objects.get(pk=self.employee.pk)  # drop the permission cache
        self.assertTrue(self.employee.has_perm("chat.manage_knowledge_base"))
        self.assertFalse(self.employee.has_perm("chat.view_organization_analytics"))

        form.pop("can_upload_policies")
        self.client.post(url, form)
        self.assertFalse(User.objects.get(pk=self.employee.pk).has_perm("chat.manage_knowledge_base"))

    def test_approve_button_applies_change_but_not_for_the_requester(self):
        ticket = Ticket.objects.create(user=self.employee, summary="VPN is down", priority="normal")
        own = SupportAction.objects.create(ticket=ticket, action_type="priority", proposed_value="urgent",
                                           rationale="mine", requested_by=self.admin_user)
        other = SupportAction.objects.create(ticket=ticket, action_type="priority", proposed_value="high",
                                             rationale="triage", requested_by=self.employee)
        self.client.force_login(self.admin_user)

        listing = self.client.get("/admin/chat/supportaction/")
        self.assertContains(listing, "Waiting for someone else")
        self.assertContains(listing, f"/admin/chat/supportaction/{other.pk}/decide/approve/")

        self.client.post(f"/admin/chat/supportaction/{own.pk}/decide/approve/")
        self.client.post(f"/admin/chat/supportaction/{other.pk}/decide/approve/")

        own.refresh_from_db()
        other.refresh_from_db()
        ticket.refresh_from_db()
        self.assertEqual(own.status, "pending")
        self.assertEqual(other.status, "approved")
        self.assertEqual(ticket.priority, "high")

    def test_decide_requires_post(self):
        ticket = Ticket.objects.create(user=self.employee, summary="x")
        action = SupportAction.objects.create(ticket=ticket, action_type="status", proposed_value="closed",
                                              rationale="r", requested_by=self.employee)
        self.client.force_login(self.admin_user)

        self.assertEqual(self.client.get(f"/admin/chat/supportaction/{action.pk}/decide/approve/").status_code, 405)
        action.refresh_from_db()
        self.assertEqual(action.status, "pending")
