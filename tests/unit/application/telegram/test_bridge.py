"""Telegram: pareamento, só o dono, confirmação e a chave do bot fora do log."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import httpx
import pytest

from shiro.application.devices.confirmations import RemoteConfirmations
from shiro.application.telegram.bridge import (
    Incoming,
    TelegramBridge,
    TelegramError,
    telegram_rule,
)
from shiro.domain.models import DecisionKind
from shiro.infrastructure.system.telegram import HideBotKey, OwnerFile, TelegramClient

ME, STRANGER = 7, 8


class Api:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []

    async def updates(self) -> list[Incoming]:
        await asyncio.sleep(60)
        return []

    async def send(self, user_id: int, text: str) -> None:
        self.sent.append((user_id, text))


def msg(text: str, user: int = ME, *, private: bool = True, at: float = 1000.0) -> Incoming:
    return Incoming(user, private, text, at)


def bridge(tmp_path: Path, clock: list[float]) -> tuple[TelegramBridge, Api, OwnerFile]:
    api, owner = Api(), OwnerFile(tmp_path / "telegram.json")
    return TelegramBridge(api, owner, clock=lambda: clock[0], now=lambda: 1000.0), api, owner


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def test_only_who_has_the_code_becomes_the_owner(tmp_path: Path) -> None:
    clock = [0.0]
    phone, api, owner = bridge(tmp_path, clock)
    await phone.receive(msg("12345678", STRANGER))
    assert api.sent == []  # sem código valendo, nem responde

    code = phone.new_code()
    await phone.receive(msg(code, private=False))
    assert owner.load() is None  # grupo não vale
    for _ in range(5):
        await phone.receive(msg("00000000" if code != "00000000" else "1" * 8, STRANGER))
    await phone.receive(msg(code))
    assert owner.load() is None  # tentativas demais: precisa de um código novo

    code = phone.new_code()
    clock[0] = 601.0
    await phone.receive(msg(code))
    assert owner.load() is None  # venceu

    await phone.receive(msg(phone.new_code()))
    assert owner.load() == ME and phone.paired
    assert "sou eu" in api.sent[-1][1]


async def test_owner_talks_and_strangers_are_ignored(tmp_path: Path) -> None:
    OwnerFile(tmp_path / "telegram.json").save(ME)
    phone, api, _ = bridge(tmp_path, [0.0])
    asked: list[str] = []

    async def run(text: str) -> str:
        asked.append(text)
        return "São 18h."

    phone.start(run, None)
    try:
        await phone.receive(msg("que horas são?"))
        await phone.receive(msg("apaga tudo", STRANGER))
        await phone.receive(msg("desliga o PC", at=100.0))
        await settle()
        assert asked == ["que horas são?"]
        assert (ME, "São 18h.") in api.sent and all(user == ME for user, _ in api.sent)
        assert any("desligada" in text for _, text in api.sent)
        await phone.notify("Aprendi!")
        assert api.sent[-1] == (ME, "Aprendi!")
    finally:
        await phone.aclose()


@pytest.mark.parametrize(
    ("kind", "expected"),
    [(DecisionKind.CONFIRM_VOICE, True), (DecisionKind.CONFIRM_PHYSICAL, False)],
)
async def test_confirmation_by_message(tmp_path: Path, kind: DecisionKind, expected: bool) -> None:
    OwnerFile(tmp_path / "telegram.json").save(ME)
    phone, api, _ = bridge(tmp_path, [0.0])
    confirmations = RemoteConfirmations(timeout_s=0.2)
    got: list[bool] = []

    async def run(text: str) -> str:
        got.append(await confirmations.ask("Apagar a nota?", kind))
        return "ok"

    phone.start(run, confirmations)
    try:
        await phone.receive(msg("apaga a nota"))
        await settle()
        assert "Apagar a nota?" in api.sent[-1][1]
        await phone.receive(msg("sim"))
        await asyncio.sleep(0.3)
        assert got == [expected]
    finally:
        await phone.aclose()


async def test_question_from_the_pc_is_not_sent_nor_answered(tmp_path: Path) -> None:
    OwnerFile(tmp_path / "telegram.json").save(ME)
    phone, api, _ = bridge(tmp_path, [0.0])
    confirmations = RemoteConfirmations(timeout_s=0.05)

    async def run(text: str) -> str:
        return "oi"

    phone.start(run, confirmations)
    try:
        asking = asyncio.create_task(confirmations.ask("Mandar?", DecisionKind.CONFIRM_VOICE))
        await settle()
        await phone.receive(msg("sim"))
        assert await asking is False
        assert all("Mandar?" not in text for _, text in api.sent)
    finally:
        await phone.aclose()


async def test_client_reads_messages_and_never_shows_the_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bodies: list[dict[str, object]] = []

    def reply(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        if request.url.path.endswith("sendMessage"):
            raise httpx.ConnectError("falhou em " + str(request.url))
        update = {
            "update_id": 41,
            "message": {"from": {"id": 7}, "chat": {"type": "private"}, "text": "oi", "date": 5},
        }
        return httpx.Response(200, json={"ok": True, "result": [update]})

    client = TelegramClient("123:SEGREDO", httpx.AsyncClient(transport=httpx.MockTransport(reply)))
    with caplog.at_level(logging.INFO, logger="httpx"):
        assert await client.updates() == [Incoming(7, True, "oi", 5.0)]
        await client.updates()
        assert bodies[1]["offset"] == 42
        with pytest.raises(TelegramError) as caught:
            await client.send(7, "oi")
    assert "SEGREDO" not in str(caught.value) and "SEGREDO" not in caplog.text
    assert "bot***" in caplog.text
    assert any(isinstance(f, HideBotKey) for f in logging.getLogger("httpx").filters)
    await client.aclose()


def test_phrases() -> None:
    assert telegram_rule("Shiro, pareia o Telegram") == [("pair_telegram", {})]
    assert telegram_rule("abre o telegram") is None
