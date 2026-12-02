"""Encrypted-record backing store in the signed-in user's private Google Drive.

The caller must encrypt sensitive payloads before writing them here. Files are
created by this app in the user's private UNTRACED_PRIVATE_STORAGE folder.
"""
from __future__ import annotations

import json
import os
import tempfile


def _context():
    import streamlit as st
    from services.google_drive import connected, drive_oauth_config

    session = st.session_state
    config = drive_oauth_config(st.secrets)
    if not connected(session):
        raise RuntimeError("Connect Google Drive in Settings to access private account storage.")
    return session, config


def get_json(object_key: str) -> dict | None:
    from services.google_drive import _find_file, download_file

    session, config = _context()
    file_id = _find_file(session, config, object_key)
    if not file_id:
        return None
    path = None
    try:
        with tempfile.NamedTemporaryFile(prefix="untraced-vault-", suffix=".json", delete=False) as handle:
            path = handle.name
        download_file(file_id, path, session, config)
        with open(path, "r", encoding="utf-8") as source:
            value = json.load(source)
        if not isinstance(value, dict):
            raise ValueError("Private Drive record is not a JSON object.")
        return value
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


def put_json(object_key: str, value: dict) -> None:
    from services.google_drive import upload_file

    session, config = _context()
    path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", prefix="untraced-vault-", suffix=".json", delete=False
        ) as handle:
            json.dump(value, handle, separators=(",", ":"))
            path = handle.name
        upload_file(path, object_key, session, config)
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


def delete_object(object_key: str) -> bool:
    from services.google_drive import _find_file, delete_file

    session, config = _context()
    file_id = _find_file(session, config, object_key)
    return bool(file_id and delete_file(file_id, session, config))
