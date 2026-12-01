import unittest
from unittest.mock import patch

from services.auth_center import _permission_object_key, save_permission_choice


class PermissionPersistenceTests(unittest.TestCase):
    def test_permission_key_is_user_scoped_and_does_not_expose_email(self):
        key = _permission_object_key("Patya@example.com")
        self.assertTrue(key.startswith("users/"))
        self.assertTrue(key.endswith("/settings/permissions.json"))
        self.assertNotIn("Patya", key)
        self.assertEqual(key, _permission_object_key("patya@example.com"))

    def test_invalid_permission_choice_is_rejected(self):
        with self.assertRaises(ValueError):
            save_permission_choice({}, "permission_gemini_ai", "maybe")

    def test_missing_r2_keeps_choice_session_only(self):
        session = {}
        fake_streamlit = type("FakeStreamlit", (), {
            "user": type("User", (), {"email": "patya@example.com"})()
        })()
        with patch.dict("sys.modules", {"streamlit": fake_streamlit}), \
             patch("services.storage.storage_configured", return_value=False):
            saved = save_permission_choice(session, "permission_gemini_ai", "allowed")
        self.assertFalse(saved)
        self.assertEqual(session["permission_gemini_ai"], "allowed")
        self.assertFalse(session["permission_choices_persistent"])

    def test_r2_persists_choice(self):
        session = {}
        fake_streamlit = type("FakeStreamlit", (), {
            "user": type("User", (), {"email": "patya@example.com"})()
        })()
        with patch.dict("sys.modules", {"streamlit": fake_streamlit}), \
             patch("services.storage.storage_configured", return_value=True), \
             patch("services.storage.get_json", return_value={}), \
             patch("services.storage.put_json") as put:
            saved = save_permission_choice(session, "permission_google_flow", "denied")
        self.assertTrue(saved)
        self.assertTrue(session["permission_choices_persistent"])
        put.assert_called_once()
        self.assertEqual(put.call_args.args[1]["permission_google_flow"], "denied")


if __name__ == "__main__":
    unittest.main()
