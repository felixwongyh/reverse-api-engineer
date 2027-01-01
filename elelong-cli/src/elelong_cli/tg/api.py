"""Minimal Telegram Bot API client (stdlib only).

Only the methods the bot needs are implemented: getUpdates, sendMessage,
editMessageText, answerCallbackQuery and sendDocument (multipart upload).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from ..http import HttpClient, HttpError

DEFAULT_BASE = "https://api.telegram.org"
MAX_TEXT = 4096


class TelegramError(RuntimeError):
    pass


def encode_multipart(
    fields: dict[str, Any],
    files: dict[str, tuple[str, bytes, str]] | None = None,
) -> tuple[bytes, str]:
    boundary = "----elelong" + uuid.uuid4().hex
    chunks: list[bytes] = []
    for name, value in fields.items():
        if value is None:
            continue
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    for name, (filename, content, content_type) in (files or {}).items():
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
            f'filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'.encode()
        )
        chunks.append(content)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _guess_type(filename: str) -> str:
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return {
        "pdf": "application/pdf",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "tif": "image/tiff",
        "tiff": "image/tiff",
    }.get(suffix, "application/octet-stream")


def _markup(markup: dict | None) -> str | None:
    return json.dumps(markup, ensure_ascii=False) if markup else None


class TelegramApi:
    def __init__(
        self,
        token: str,
        base: str = DEFAULT_BASE,
        http: HttpClient | None = None,
    ) -> None:
        self.token = token
        self.base = base.rstrip("/")
        self.http = http or HttpClient(timeout=65.0, delay=0.0)

    def call(self, method: str, params: dict | None = None, files: dict | None = None) -> Any:
        url = f"{self.base}/bot{self.token}/{method}"
        try:
            if files:
                body, content_type = encode_multipart(params or {}, files)
                raw = self.http.post_bytes(url, body, content_type)
            else:
                raw = self.http.request(url, params=params)
        except HttpError as exc:
            raise TelegramError(str(exc)) from exc

        try:
            payload = json.loads(raw)
        except ValueError as exc:
            raise TelegramError(f"invalid Telegram response: {raw[:200]!r}") from exc
        if not payload.get("ok"):
            description = payload.get("description") or str(payload)[:200]
            raise TelegramError(description)
        return payload.get("result")

    # -- messages ---------------------------------------------------------
    def send_message(
        self,
        chat_id: int | str,
        text: str,
        markup: dict | None = None,
        preview: bool = False,
    ) -> dict:
        return self.call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text[:MAX_TEXT],
                "parse_mode": "HTML",
                "disable_web_page_preview": "false" if preview else "true",
                "reply_markup": _markup(markup),
            },
        )

    def edit_message_text(
        self,
        chat_id: int | str,
        message_id: int,
        text: str,
        markup: dict | None = None,
    ) -> Any:
        return self.call(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text[:MAX_TEXT],
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
                "reply_markup": _markup(markup),
            },
        )

    def answer_callback(self, callback_id: str, text: str | None = None, alert: bool = False) -> Any:
        return self.call(
            "answerCallbackQuery",
            {
                "callback_query_id": callback_id,
                "text": (text or "")[:200] or None,
                "show_alert": "true" if alert else "false",
            },
        )

    def send_document(
        self,
        chat_id: int | str,
        filename: str,
        content: bytes,
        caption: str | None = None,
        markup: dict | None = None,
        content_type: str | None = None,
    ) -> dict:
        fields = {
            "chat_id": chat_id,
            "caption": (caption or "")[:1024] or None,
            "parse_mode": "HTML",
            "reply_markup": _markup(markup),
        }
        return self.call(
            "sendDocument",
            fields,
            files={"document": (filename, content, content_type or _guess_type(filename))},
        )

    def send_photos(
        self,
        chat_id: int | str,
        items: list[tuple[str, bytes, str]],
        caption: str | None = None,
        chunk: int = 10,
    ) -> list:
        """Albums hold at most 10 photos, so longer sets go out as several albums."""
        results = []
        pending = list(items)
        while pending:
            group, pending = pending[:chunk], pending[chunk:]
            results.append(self._send_photo_group(chat_id, group, caption if not results else None))
        return results

    def _send_photo_group(
        self,
        chat_id: int | str,
        items: list[tuple[str, bytes, str]],
        caption: str | None = None,
    ) -> Any:
        if len(items) == 1:
            filename, content, content_type = items[0]
            return self.call(
                "sendPhoto",
                {"chat_id": chat_id, "caption": (caption or "")[:1024] or None, "parse_mode": "HTML"},
                files={"photo": (filename, content, content_type)},
            )
        media = []
        files = {}
        for index, (filename, content, content_type) in enumerate(items):
            key = f"photo{index}"
            entry = {"type": "photo", "media": f"attach://{key}"}
            if index == 0 and caption:
                entry["caption"] = caption[:1024]
                entry["parse_mode"] = "HTML"
            media.append(entry)
            files[key] = (filename, content, content_type)
        return self.call(
            "sendMediaGroup",
            {"chat_id": chat_id, "media": json.dumps(media, ensure_ascii=False)},
            files=files,
        )

    def get_me(self) -> dict:
        return self.call("getMe", {})

    # -- updates ----------------------------------------------------------
    def get_updates(self, offset: int | None = None, timeout: int = 25) -> list[dict]:
        return self.call(
            "getUpdates",
            {
                "offset": offset,
                "timeout": timeout,
                "allowed_updates": json.dumps(["message", "callback_query"]),
            },
        )
