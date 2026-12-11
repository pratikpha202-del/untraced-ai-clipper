import unittest

from services.google_drive_picker import build_drive_folder_picker, drive_picker_config


class GoogleDrivePickerTests(unittest.TestCase):
    def test_picker_config_reads_nested_secrets(self):
        config = drive_picker_config({
            "google_drive_picker": {
                "api_key": "public-key",
                "project_number": "123456789",
            }
        })
        self.assertEqual(config, {"api_key": "public-key", "project_number": "123456789"})

    def test_picker_config_supports_top_level_compatibility_keys(self):
        config = drive_picker_config({
            "GOOGLE_PICKER_API_KEY": "public-key",
            "GOOGLE_CLOUD_PROJECT_NUMBER": "123456789",
        })
        self.assertEqual(config["api_key"], "public-key")
        self.assertEqual(config["project_number"], "123456789")

    def test_picker_html_uses_folder_only_view_and_selected_access_token(self):
        html = build_drive_folder_picker(
            api_key="key", project_number="123", access_token="token"
        )
        self.assertIn("google.picker.ViewId.FOLDERS", html)
        self.assertIn(".setSelectFolderEnabled(true)", html)
        self.assertIn("drive_picker_folder_id", html)
        self.assertIn('"token"', html)

    def test_picker_requires_all_credentials(self):
        with self.assertRaises(ValueError):
            build_drive_folder_picker(api_key="", project_number="123", access_token="token")


if __name__ == "__main__":
    unittest.main()
