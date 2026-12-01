from services.telegram_bot import _allowed_user_ids, parse_story_request


def test_parse_story_command_with_language_and_duration():
    assert parse_story_request("/story A haunted railway station | Marathi | 10") == (
        "A haunted railway station", "Marathi", 10
    )


def test_parse_script_defaults_to_english_eight_minutes():
    assert parse_story_request("/script Mystery in the mountains") == (
        "Mystery in the mountains", "English", 8
    )


def test_parse_clamps_duration_to_supported_range():
    assert parse_story_request("/story Short story | Hindi | 3") == (
        "Short story", "Hindi", 7
    )


def test_parse_rejects_empty_topic():
    try:
        parse_story_request("/story")
    except ValueError as error:
        assert "Topic missing" in str(error)
    else:
        raise AssertionError("Expected missing topic to be rejected")


def test_allowed_user_ids_reads_only_numeric_ids(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "12345, not-an-id, 67890")
    assert _allowed_user_ids() == {12345, 67890}
