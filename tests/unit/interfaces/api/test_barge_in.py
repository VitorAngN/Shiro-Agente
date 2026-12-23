"""Interromper a fala: só quem pede para parar, nunca o eco da própria voz."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, cast

import pytest

from shiro.interfaces.api.engine import VoiceBox, is_echo
from shiro.interfaces.voice.session import Phase


class Session:
    phase = Phase.SPEAKING

    def __init__(self, unsaid: str, speech: str = "") -> None:
        self.unsaid, self.speech, self.stopped = unsaid, speech, 0

    def interrupt(self) -> None:
        self.stopped += 1


def box(session: Session) -> tuple[VoiceBox, list[str | None]]:
    voice = VoiceBox(cast("Any", SimpleNamespace()), asyncio.Lock())
    voice._session = cast("Any", session)  # pyright: ignore[reportPrivateUsage]
    asked: list[str | None] = []

    async def after(text: str | None) -> None:
        asked.append(text)

    voice._after_name = after  # type: ignore[method-assign]  # pyright: ignore[reportPrivateUsage]
    return voice, asked


async def test_name_alone_does_not_stop_a_long_reading() -> None:
    reading, short = Session("x" * 900), Session("Pronto.")
    box(reading)[0].wake()
    box(short)[0].wake()
    assert (reading.stopped, short.stopped) == (0, 1)


@pytest.mark.parametrize("text", ["para", "para de ler", "pausa a leitura", "chega por favor"])
async def test_stop_words_only_stop(text: str) -> None:
    session = Session("x" * 900)
    voice, asked = box(session)
    voice.command(text)
    await asyncio.sleep(0)
    assert session.stopped == 1 and asked == []


async def test_another_request_stops_and_is_answered() -> None:
    session = Session("x" * 900)
    voice, asked = box(session)
    voice.command("lê a partir do parágrafo 3")
    await asyncio.sleep(0.01)
    assert session.stopped == 1 and asked == ["lê a partir do parágrafo 3"]


async def test_her_own_voice_is_ignored() -> None:
    session = Session("x" * 900, "O velho capitão olhou para o mar e sorriu.")
    voice, asked = box(session)
    voice.command("olhou para o mar")
    await asyncio.sleep(0)
    assert session.stopped == 0 and asked == []
    assert not is_echo("para", "olhou para o mar")
