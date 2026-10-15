import json
import sys
from types import ModuleType
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import Conversation


User = get_user_model()


class AuthenticationTests(TestCase):
    def test_index_redirects_anonymous_users_to_login(self):
        response = self.client.get("/")

        self.assertRedirects(response, "/accounts/login/?next=/")

    def test_login_page_includes_face_image_field(self):
        response = self.client.get("/accounts/login/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="face-image"')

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
                    {"type": "done", "final_answer": "Hello!"},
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
        ask_stream.assert_called_once_with("Hello", history=[])
