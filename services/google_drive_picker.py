"""Google Picker bridge for selecting an existing private Drive folder.

The OAuth access token is passed only to the authenticated user's browser session
for the official Picker UI. The app uses the narrow drive.file scope; selecting a
folder explicitly grants this app access to that folder and its contents.
"""
from __future__ import annotations

import json
from typing import Any


def drive_picker_config(secrets_obj: Any) -> dict[str, str]:
    """Read the non-secret Picker API key and Cloud project number from secrets."""
    try:
        block = secrets_obj.get("google_drive_picker", {})
        return {
            "api_key": str(block.get("api_key") or secrets_obj.get("GOOGLE_PICKER_API_KEY") or "").strip(),
            "project_number": str(
                block.get("project_number") or secrets_obj.get("GOOGLE_CLOUD_PROJECT_NUMBER") or ""
            ).strip(),
        }
    except Exception:
        return {"api_key": "", "project_number": ""}


def build_drive_folder_picker(*, api_key: str, project_number: str, access_token: str) -> str:
    """Return a small Google Picker UI that reports only the chosen folder ID to Streamlit."""
    if not api_key or not project_number or not access_token:
        raise ValueError("Google Picker API key, project number and Drive access token are required.")
    api_key_js = json.dumps(api_key)
    project_js = json.dumps(project_number)
    token_js = json.dumps(access_token)
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<script src="https://apis.google.com/js/api.js"></script>
<style>
body {{ margin:0; font:14px Arial,sans-serif; color:#e5e7eb; background:transparent; }}
button {{ border:0; border-radius:9px; padding:12px 18px; background:#a51d2d; color:white; font-weight:700; cursor:pointer; }}
#status {{ margin-left:10px; color:#9ca3af; }}
</style></head><body>
<button id="pick" type="button" disabled>Select Google Drive folder</button><span id="status">Loading secure folder picker…</span>
<script>
const API_KEY = {api_key_js};
const PROJECT_NUMBER = {project_js};
const ACCESS_TOKEN = {token_js};
const button = document.getElementById("pick");
const status = document.getElementById("status");
function pickerCallback(data) {{
  if (data.action === google.picker.Action.PICKED && data.docs && data.docs.length) {{
    const folderId = data.docs[0].id;
    status.textContent = "Folder selected. Verifying…";
    const target = new URL(window.parent.location.href);
    target.search = "";
    target.hash = "";
    target.searchParams.set("drive_picker_folder_id", folderId);
    window.parent.location.assign(target.toString());
  }} else if (data.action === google.picker.Action.CANCEL) {{
    status.textContent = "No folder selected.";
  }}
}}
function openPicker() {{
  const folderView = new google.picker.DocsView(google.picker.ViewId.FOLDERS)
    .setIncludeFolders(true)
    .setSelectFolderEnabled(true)
    .setMimeTypes("application/vnd.google-apps.folder");
  const picker = new google.picker.PickerBuilder()
    .addView(folderView)
    .setOAuthToken(ACCESS_TOKEN)
    .setDeveloperKey(API_KEY)
    .setAppId(PROJECT_NUMBER)
    .setCallback(pickerCallback)
    .build();
  picker.setVisible(true);
}}
button.addEventListener("click", openPicker);
gapi.load("picker", {{ callback: () => {{
  button.disabled = false;
  status.textContent = "Choose the UNTRACED_MASTER_ASSETS folder.";
}} }});
</script></body></html>"""


