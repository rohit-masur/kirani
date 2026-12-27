import io
import json

import pytest

from kirani_server import model


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[dict, float]]:
    """Replaces the HTTP call to Ollama; records each request body and its timeout."""
    calls: list[tuple[dict, float]] = []

    def fake_urlopen(request, timeout: float) -> io.BytesIO:
        calls.append((json.loads(request.data), timeout))
        return io.BytesIO(json.dumps({"message": {"content": "{}"}}).encode())

    monkeypatch.setattr(model.urllib.request, "urlopen", fake_urlopen)
    return calls


def test_text_call_has_no_images(sent: list[tuple[dict, float]]) -> None:
    model.ask_model("hi", {"type": "object"})

    body, timeout = sent[0]
    assert "images" not in body["messages"][0]
    assert body["think"] is False and timeout == model.TIMEOUT_SECONDS


def test_vision_call_sends_photos_with_a_bigger_context(sent: list[tuple[dict, float]]) -> None:
    assert model.ask_vision("read", {"type": "object"}, ["b64a", "b64b"]) == "{}"

    body, timeout = sent[0]
    assert body["messages"][0]["images"] == ["b64a", "b64b"]
    assert body["options"] == {"temperature": 0, "num_ctx": 8192}
    assert body["think"] is False and timeout == model.VISION_TIMEOUT_SECONDS


def test_a_text_call_can_wait_behind_another_copys_receipt(sent: list[tuple[dict, float]]) -> None:
    """All copies share one model that works on one request at a time; a 4-photo receipt takes
    ~8 minutes, so a text message waits up to 10 before giving up (ADR 0037)."""
    model.ask_model("hi", {"type": "object"})

    _, timeout = sent[0]
    assert timeout == 600
