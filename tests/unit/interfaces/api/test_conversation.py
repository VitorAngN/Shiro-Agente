"""Conversa aberta: responde sem o nome, sem conversar com a própria voz (ADR-0031)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, cast

import pytest

from shiro.application.editor.coder import NOT_FOR_ME
from shiro.domain.models import AgentResult, Tier
from shiro.interfaces.api.conversation import Move, decide
from shiro.interfaces.api.engine import VoiceBox
from shiro.interfaces.voice.session import Phase

SPEECH = "Na linha sete a soma pode virar uma linha só. Quer que eu troque?"


@pytest.mark.parametrize(
    ("text", "speaking", "busy", "move"),
    [
        ("e se a lista vier vazia?", False, False, Move.ANSWER),
        ("e se a lista vier vazia?", False, True, Move.LATER),
        ("muda o nome para media", True, True, Move.LATER),
        ("E como eu resolvo isso que falta?", True, True, Move.LATER),
        ("Para", True, True, Move.STOP),
        ("espera", False, False, Move.IGNORE),
        ("aceita", False, False, Move.ANSWER),
        ("hum", False, False, Move.IGNORE),
        ("a soma pode virar uma linha", False, False, Move.IGNORE),
        ("soma pode ver uma linha sol", True, True, Move.IGNORE),
        ("quero que troque sim", False, False, Move.ANSWER),
    ],
)
def test_what_to_do_with_each_phrase(text: str, speaking: bool, busy: bool, move: Move) -> None:
    got = decide(
        text, speaking=speaking, busy=busy, speech=SPEECH, known=lambda said: said == "aceita"
    )
    assert got is move


class Session:
    phase = Phase.IDLE

    def __init__(self) -> None:
        self.said: list[str] = []
        self.beeps = 0

    def recent_speech(self) -> str:
        return ""

    async def acknowledge(self) -> None:
        self.beeps += 1

    async def answer(self, result: AgentResult) -> bool:
        self.said.append(result.text)
        return True


async def test_talk_goes_on_while_she_thinks_and_skips_what_was_not_for_her() -> None:
    asked: list[str] = []
    thinking = asyncio.Event()

    async def run_turn(text: str) -> AgentResult:
        asked.append(text)
        await thinking.wait()
        return AgentResult(text=NOT_FOR_ME if "gol" in text else f"re: {text}", tier=Tier.T0)

    on = SimpleNamespace(talking=True)
    app = SimpleNamespace(
        editor=SimpleNamespace(companion=on, session=SimpleNamespace(in_use=lambda: True)),
        agent=SimpleNamespace(run_turn=run_turn),
        router=SimpleNamespace(match_tier0=lambda text: None),
    )
    voice = VoiceBox(cast("Any", app), asyncio.Lock())
    session = Session()
    voice._session = cast("Any", session)  # pyright: ignore[reportPrivateUsage]
    assert voice.talking()

    voice.spoken("o que falta aqui?")
    await asyncio.sleep(0.01)
    voice.spoken("e também o nome")
    voice.command("da função")
    thinking.set()
    await asyncio.sleep(0.05)
    assert asked == ["o que falta aqui?", "e também o nome da função"]
    assert session.said == ["re: o que falta aqui?", "re: e também o nome da função"]

    voice.spoken("olha o gol do cara")
    await asyncio.sleep(0.05)
    assert len(session.said) == 2 and len(voice.history) == 2
    assert session.beeps == 3
    on.talking = False
    assert not voice.talking()
