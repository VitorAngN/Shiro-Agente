"""Cliente da API de bots do Telegram e onde fica guardado o dono.

A chave do bot faz parte do endereço, então nem o log do ``httpx`` nem os erros daqui
podem mostrar o endereço.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import httpx

from shiro.application.telegram.bridge import Incoming, TelegramError

_SECRET = re.compile(r"/bot[^/\s\"]+")
_POLL_S = 50
_MAX_MESSAGE = 4000


class HideBotKey(logging.Filter):
    """Troca a chave do bot por ``***`` nas linhas do ``httpx``."""

    def filter(self, record: logging.LogRecord) -> bool:
        text = record.getMessage()
        if "/bot" in text:
            record.msg, record.args = _SECRET.sub("/bot***", text), ()
        return True


class TelegramClient:
    def __init__(self, key: str, http: httpx.AsyncClient | None = None) -> None:
        logger = logging.getLogger("httpx")
        if not any(isinstance(f, HideBotKey) for f in logger.filters):
            logger.addFilter(HideBotKey())
        self._base = f"https://api.telegram.org/bot{key}"
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(15.0, read=_POLL_S + 15))
        self._next = 0

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _call(self, method: str, body: dict[str, Any]) -> Any:
        try:
            response = await self._http.post(f"{self._base}/{method}", json=body)
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            msg = f"{method}: {type(exc).__name__}"
            raise TelegramError(msg) from None  # o erro original traz o endereço com a chave
        if not isinstance(data, dict) or not data.get("ok"):  # pyright: ignore[reportUnknownMemberType]
            why = data.get("description") if isinstance(data, dict) else "resposta inválida"  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
            msg = f"{method}: {why}"
            raise TelegramError(msg)
        return data["result"]  # pyright: ignore[reportUnknownVariableType]

    async def updates(self) -> list[Incoming]:
        found = await self._call(
            "getUpdates",
            {"offset": self._next, "timeout": _POLL_S, "allowed_updates": ["message"]},
        )
        messages: list[Incoming] = []
        for item in found:
            self._next = max(self._next, int(item["update_id"]) + 1)
            message = item.get("message") or {}
            sender = message.get("from") or {}
            if "id" not in sender:
                continue
            messages.append(
                Incoming(
                    user_id=int(sender["id"]),
                    private=(message.get("chat") or {}).get("type") == "private",
                    text=str(message.get("text") or ""),
                    sent_at=float(message.get("date") or 0),
                )
            )
        return messages

    async def send(self, user_id: int, text: str) -> None:
        for start in range(0, max(len(text), 1), _MAX_MESSAGE):
            part = text[start : start + _MAX_MESSAGE] or "Feito."
            await self._call("sendMessage", {"chat_id": user_id, "text": part})


class OwnerFile:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> int | None:
        try:
            return int(json.loads(self._path.read_text(encoding="utf-8"))["owner"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def save(self, user_id: int) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps({"owner": user_id}), encoding="utf-8")
