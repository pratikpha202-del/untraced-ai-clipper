from __future__ import annotations

import pytest

from services.instagram import (
    create_reel_container,
    get_reel_container_status,
    publish_reel,
)


class FakeResponse:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code
        self.ok = 200 <= status_code < 300

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)


@pytest.fixture(autouse=True)
def instagram_credentials(monkeypatch):
    monkeypatch.setenv("INSTAGRAM_USER_ID", "123456")
    monkeypatch.setenv("INSTAGRAM_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("INSTAGRAM_GRAPH_API_VERSION", "v25.0")


def test_create_reel_container_requires_public_url():
    with pytest.raises(ValueError, match="public HTTP"):
        create_reel_container("/tmp/reel.mp4", "caption")


def test_create_reel_container_uses_reels_media_type():
    session = FakeSession([FakeResponse({"id": "container-1"})])
    result = create_reel_container(
        "https://cdn.example/reel.mp4", "caption", session=session
    )
    assert result == "container-1"
    method, url, kwargs = session.calls[0]
    assert method == "POST"
    assert url.endswith("/v25.0/123456/media")
    assert kwargs["data"]["media_type"] == "REELS"
    assert kwargs["data"]["video_url"] == "https://cdn.example/reel.mp4"
    assert kwargs["headers"]["Authorization"] == "Bearer test-token"


def test_get_reel_container_status():
    session = FakeSession([FakeResponse({"status_code": "FINISHED", "status": "ready"})])
    result = get_reel_container_status("container-1", session=session)
    assert result["status_code"] == "FINISHED"
    assert session.calls[0][2]["params"]["fields"] == "status_code,status"


def test_publish_reel_waits_until_finished_then_publishes():
    session = FakeSession([
        FakeResponse({"id": "container-1"}),
        FakeResponse({"status_code": "IN_PROGRESS"}),
        FakeResponse({"status_code": "FINISHED"}),
        FakeResponse({"id": "media-1"}),
    ])
    waits = []
    result = publish_reel(
        "https://cdn.example/reel.mp4", "caption", session=session,
        sleep_fn=waits.append, poll_interval=3,
    )
    assert result == {
        "container_id": "container-1",
        "media_id": "media-1",
        "status": "published",
    }
    assert waits == [3]
    assert session.calls[-1][0] == "POST"
    assert session.calls[-1][1].endswith("/v25.0/123456/media_publish")
    assert session.calls[-1][2]["data"] == {"creation_id": "container-1"}


def test_publish_reel_does_not_publish_after_processing_error():
    session = FakeSession([
        FakeResponse({"id": "container-1"}),
        FakeResponse({"status_code": "ERROR", "status": "Unsupported video"}),
    ])
    with pytest.raises(RuntimeError, match="Unsupported video"):
        publish_reel(
            "https://cdn.example/reel.mp4", "caption", session=session,
            sleep_fn=lambda _: None,
        )
    assert len(session.calls) == 2


def test_publish_reel_timeout_does_not_publish():
    session = FakeSession([
        FakeResponse({"id": "container-1"}),
        FakeResponse({"status_code": "IN_PROGRESS"}),
    ])
    with pytest.raises(TimeoutError, match="has not been published"):
        publish_reel(
            "https://cdn.example/reel.mp4", "caption", session=session,
            max_wait_seconds=0, sleep_fn=lambda _: None,
        )
    assert len(session.calls) == 2


def test_publish_reel_requires_credentials(monkeypatch):
    monkeypatch.delenv("INSTAGRAM_USER_ID")
    monkeypatch.delenv("INSTAGRAM_ACCESS_TOKEN")
    with pytest.raises(RuntimeError, match="not configured"):
        publish_reel("https://cdn.example/reel.mp4", "caption")
