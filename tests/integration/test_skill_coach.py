"""Guardar o que deu certo e consertar a habilidade que falhou, na montagem real."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from shiro.application.skills.coach import SkillCoach, short_name
from shiro.application.skills.service import Skills
from shiro.domain.events import TurnFinished
from shiro.domain.models import (
    AgentResult,
    CallOutcome,
    ExecutedCall,
    RiskLevel,
    Tier,
    ToolCall,
    ToolResult,
)
from tests.fakes.agent import SAO_PAULO, FixedClock
from tests.integration.test_skill_learning import Teacher, recipe, start

NOW = datetime(2026, 12, 27, 18, 0, tzinfo=SAO_PAULO)


def did(name: str, /, *, ok: bool = True, **args: object) -> ExecutedCall:
    return ExecutedCall(
        call=ToolCall(id="1", name=name, arguments=args),
        risk=RiskLevel.R1,
        outcome=CallOutcome.ALLOWED,
        reason="",
        result=ToolResult(ok=ok, content="feito" if ok else "não achei o botão"),
    )


def turn(text: str, *calls: ExecutedCall, tier: Tier = Tier.T2) -> TurnFinished:
    return TurnFinished(
        trace_id="t",
        session_id="s",
        channel="text",
        text=text,
        started_at=NOW,
        result=AgentResult(text="", tier=tier, calls=calls),
    )


class NoStore:
    async def all(self) -> list[object]:
        return []


def coach(notices: list[str], now: list[float], *, group: str = "control") -> SkillCoach:
    async def notify(text: str) -> None:
        notices.append(text)

    return SkillCoach(
        Skills(NoStore(), FixedClock(NOW)),  # type: ignore[arg-type]  # pyright: ignore[reportArgumentType]
        check=lambda _tool, _args: None,
        group_of=lambda _name: group,
        notify=notify,
        clock=lambda: now[0],
    )


async def test_offers_once_and_saves_with_the_name_said() -> None:
    notices: list[str] = []
    now = [0.0]
    helper = coach(notices, now)
    assert helper.save_rule("guarda isso") is None
    event = turn("Shiro, abre o Spotify e toca jazz", did("open_program", name="s"), did("press"))
    await helper.on_turn(event)
    await helper.on_turn(event)
    assert len(notices) == 1 and "guarda isso como" in notices[0]

    calls = helper.save_rule("guarda isso como modo jazz")
    assert (
        calls is not None and calls[0][0] == "create_skill" and calls[0][1]["name"] == "modo jazz"
    )
    assert json.loads(str(calls[0][1]["steps_json"]))[0] == {
        "tool": "open_program",
        "args": {"name": "s"},
    }
    assert helper.save_rule("salva isso") is not None
    now[0] = 1000.0
    assert helper.save_rule("guarda isso como modo jazz") is None  # já faz tempo


@pytest.mark.parametrize(
    ("event", "group"),
    [
        (turn("abre a calculadora", did("open_program")), "control"),
        (turn("abre e clica", did("open_program"), did("click_on", ok=False)), "control"),
        (turn("anota e lembra", did("add"), did("remind")), "activities"),
        (turn("modo estudo", did("a"), did("b"), tier=Tier.T0), "control"),
    ],
)
async def test_does_not_offer(event: TurnFinished, group: str) -> None:
    notices: list[str] = []
    helper = coach(notices, [0.0], group=group)
    await helper.on_turn(event)
    assert notices == [] and helper.save_rule("guarda isso") is None


def test_short_name_drops_the_call() -> None:
    assert short_name("Shiro, você pode abrir o Spotify e tocar jazz?") == "abrir o spotify e tocar"


async def test_failed_skill_is_fixed_after_approval(tmp_path: Path) -> None:
    broken = recipe(name="hora certa", steps=[{"tool": "get_time"}])
    same, fixed = broken, recipe(steps=[{"tool": "get_time"}, {"tool": "get_time"}])
    teacher = Teacher(broken, same, fixed)
    app, notices = await start(tmp_path, teacher, True, True, auto=False)
    try:
        assert app.teacher is not None and app.bus is not None
        app.teacher.start("dizer a hora")
        await app.teacher.wait()
        await app.agent.run_turn("aprova a habilidade hora certa")

        offline = did("get_time", ok=False)
        offline = offline.model_copy(update={"result": ToolResult.failure("ConnectError")})
        await app.bus.publish(turn("hora certa", offline, tier=Tier.T0))
        await app.teacher.wait()
        assert len(teacher.prompts) == 1  # internet fora do ar não é defeito da receita

        failure = turn("hora certa", did("get_time", ok=False), tier=Tier.T0)
        await app.bus.publish(failure)
        await app.teacher.wait()
        assert "não achei o botão" in teacher.prompts[1] and "iguais" in teacher.prompts[2]
        assert "já tenho um conserto" in notices[-1]
        assert len((await app.agent.run_turn("hora certa")).calls) == 1  # a antiga ainda vale

        await app.agent.run_turn("aprova a habilidade hora certa")
        assert len((await app.agent.run_turn("hora certa")).calls) == 2
        await app.bus.publish(failure)
        await app.teacher.wait()
        assert len(teacher.prompts) == 3  # não fica tentando sem parar
    finally:
        await app.aclose()
