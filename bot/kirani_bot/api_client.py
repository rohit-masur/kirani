"""Calls the Kirani API on the server."""

from typing import Any

import httpx


class ApiClient:
    def __init__(self, base_url: str, api_token: str) -> None:
        # One client for the bot's whole life: it reuses connections instead of opening one per call.
        self._http = httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_token}"},
            timeout=10,
        )

    async def submit_message(self, telegram_user_id: int, telegram_message_id: int, text: str) -> int:
        response = await self._http.post(
            "/messages",
            headers={"X-Telegram-User-Id": str(telegram_user_id)},
            json={"telegram_message_id": telegram_message_id, "text": text},
        )
        response.raise_for_status()
        return response.json()["job_id"]

    async def submit_receipt(self, telegram_user_id: int, telegram_message_id: int, photos: list[str]) -> int:
        """1–4 photos (base64) of one receipt. A longer timeout: 4 photos are ~1 MB to upload."""
        response = await self._http.post(
            "/receipts",
            headers={"X-Telegram-User-Id": str(telegram_user_id)},
            json={"telegram_message_id": telegram_message_id, "photos": photos},
            timeout=60,
        )
        response.raise_for_status()
        return response.json()["job_id"]

    async def healthy(self) -> bool:
        """Can the server do the work now? /health checks Postgres and Ollama (design §10)."""
        try:
            response = await self._http.get("/health", timeout=5)
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    async def get_job(self, telegram_user_id: int, job_id: int) -> dict[str, Any]:
        response = await self._http.get(
            f"/jobs/{job_id}", headers={"X-Telegram-User-Id": str(telegram_user_id)}
        )
        response.raise_for_status()
        return response.json()

    async def post_action(self, telegram_user_id: int, action: str) -> dict[str, Any]:
        """A tapped button: POST to the path it carries (ADR 0016). Raises for 404 / 409 etc."""
        response = await self._http.post(action, headers={"X-Telegram-User-Id": str(telegram_user_id)})
        response.raise_for_status()
        return response.json()

    async def command(self, telegram_user_id: int, method: str, path: str) -> dict[str, Any]:
        """/undo, /cancel, /help: their own endpoints, answering at once (ADR 0017)."""
        response = await self._http.request(
            method, path, headers={"X-Telegram-User-Id": str(telegram_user_id)}
        )
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._http.aclose()
