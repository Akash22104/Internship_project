from django.test import TestCase


class FaceLoginTests(TestCase):
	def test_face_login_rejects_invalid_capture(self):
		response = self.client.post(
			"/accounts/face-login/",
			{"username": "employee", "face_image": "not-an-image"},
		)

		self.assertEqual(response.status_code, 400)
		self.assertIn("camera", response.json()["error"].lower())

# Create your tests here.
