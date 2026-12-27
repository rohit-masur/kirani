"""Calls the local Ollama model (design §5, §8). Python's built-in urllib: no extra dependency."""

import json
import urllib.error
import urllib.request

OLLAMA_URL = "http://localhost:11434"  # localhost only on the server (setup.md 1.10)
MODEL = "qwen3.5:4b"  # one model reads both text messages and receipt photos (ADR 0014)
# A text message takes ~5-10 s, but the copies share one model that works on one request at a
# time, so it may wait behind another copy's receipt (~8 min for 4 photos; ADR 0037).
TIMEOUT_SECONDS = 600
VISION_TIMEOUT_SECONDS = 900  # one call reads all photos: ~2 min each, up to 4 (ADR 0014)


class ModelError(Exception):
    """Ollama couldn't be reached or answered with an error."""


def ollama_ok() -> bool:
    """Is Ollama answering? For /health (design §10): if not, the Pi keeps messages in its backlog."""
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=3):  # noqa: S310 - OLLAMA_URL is a fixed http address
            return True
    except (urllib.error.URLError, TimeoutError):
        return False


def ask_model(prompt: str, schema: dict) -> str:
    """Send one prompt; the reply is JSON text shaped by `schema` (Ollama's `format`)."""
    return _chat({"role": "user", "content": prompt}, schema, {"temperature": 0}, TIMEOUT_SECONDS)


def ask_vision(prompt: str, schema: dict, images: list[str]) -> str:
    """The same, with receipt photos (base64 text) for the model to read (ADR 0014)."""
    # Ollama's default context (4096 tokens) is too small for two receipt pages (~4200).
    options = {"temperature": 0, "num_ctx": 8192}
    message = {"role": "user", "content": prompt, "images": images}
    return _chat(message, schema, options, VISION_TIMEOUT_SECONDS)


def _chat(message: dict, schema: dict, options: dict, timeout: int) -> str:
    body = {
        "model": MODEL,
        "messages": [message],
        "format": schema,
        "stream": False,
        "think": False,  # quick parsing doesn't need the model's step-by-step reasoning
        "options": options,  # temperature 0: same input -> same answer, so results are repeatable
    }
    request = urllib.request.Request(  # noqa: S310 - OLLAMA_URL is a fixed http address
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - OLLAMA_URL is a fixed http address
            return json.load(response)["message"]["content"]
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
        raise ModelError(f"Ollama call failed: {exc}") from exc
