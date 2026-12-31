"""Minimal Telegram Bot API client (stdlib only).

Only the methods the bot needs are implemented: getUpdates, sendMessage,
editMessageText, answerCallbackQuery and sendDocument (multipart upload).
"""

from __future__ import annotations

import html
import json
import re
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
    boundary = "----auctionnetwork" + uuid.uuid4().hex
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


def _markup(markup: dict | None) -> str | None:
    return json.dumps(markup, ensure_ascii=False) if markup else None


# Telegram's HTML mode only knows a handful of tags; anything else ("<id>",
# a stray "<") is a hard 400 and the whole message is lost.
_TAG = re.compile(r"</?(?:b|i|u|s|code|pre|a|tg-spoiler)(?:\s[^>]*)?>", re.IGNORECASE)
_ENTITY_ERRORS = ("can't parse entities", "can't find end tag", "unsupported start tag")


def plain(text: str) -> str:
    """Same message with the markup taken out, for the fallback send."""
    return html.unescape(_TAG.sub("", text))


def _is_entity_error(message: str) -> bool:
    lowered = message.lower()
    return any(hint in lowered for hint in _ENTITY_ERRORS)


def fit(text: str, limit: int = MAX_TEXT) -> str:
    """Cut to the limit without leaving a half-written or unclosed tag."""
    if len(text) <= limit:
        return text
    return plain(text[: limit - 1]) + "…"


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
        try:
            return self._call(method, params, files)
        except TelegramError as exc:
            if not params or not params.get("parse_mode") or not _is_entity_error(str(exc)):
                raise
            # A broken tag must not swallow the answer: send it as plain text.
            plain_params = {k: v for k, v in params.items() if k != "parse_mode"}
            for key in ("text", "caption"):
                if isinstance(plain_params.get(key), str):
                    plain_params[key] = plain(plain_params[key])
            return self._call(method, plain_params, files)

    def _call(self, method: str, params: dict | None = None, files: dict | None = None) -> Any:
        url = f"{self.base}/bot{self.token}/{method}"
        try:
            if files:
                body, content_type = encode_multipart(params or {}, files)
                raw = self.http.post_bytes(url, body, content_type)
            else:
                raw = self.http.get_bytes(url, params)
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
                "text": fit(text),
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
                "text": fit(text),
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
        content_type: str = "application/pdf",
    ) -> dict:
        fields = {
            "chat_id": chat_id,
            "caption": fit(caption or "", 1024) or None,
            "parse_mode": "HTML",
            "reply_markup": _markup(markup),
        }
        return self.call(
            "sendDocument",
            fields,
            files={"document": (filename, content, content_type)},
        )

    def send_photo(
        self,
        chat_id: int | str,
        photo: str,
        caption: str | None = None,
        markup: dict | None = None,
    ) -> dict:
        return self.call(
            "sendPhoto",
            {
                "chat_id": chat_id,
                "photo": photo,
                "caption": (caption or "")[:1024] or None,
                "parse_mode": "HTML",
                "reply_markup": _markup(markup),
            },
        )

    def delete_message(self, chat_id: int | str, message_id: int) -> Any:
        return self.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})

    def get_file(self, file_id: str) -> dict:
        return self.call("getFile", {"file_id": file_id}) or {}

    def download_file(self, file_path: str) -> bytes:
        # no NCM cookie here: this request goes to api.telegram.org, not to the auction site
        return self.http.get_bytes(f"{self.base}/file/bot{self.token}/{file_path}")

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
