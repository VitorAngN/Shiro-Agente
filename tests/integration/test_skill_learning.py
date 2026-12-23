"""Aprender com outra IA na montagem real: receita, código novo, aprovação e uso."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from shiro.application.skills.learning import learning_rule
from shiro.bootstrap.app import App, build_app
from shiro.bootstrap.tools import Desktop
from shiro.config.settings import Settings
from shiro.domain.events import BackgroundNotice
from shiro.domain.models import Tier
from tests.fakes.agent import FakeConfirmation, FakeProvider
from tests.fakes.desktop import FakeProbe

CODE = "def run(args, http):\n    return 'Caiu ' + args['x'].upper()\n"
TESTS = (
    "def test_a():\n    assert run({'x': 'a'}, None) == 'Caiu A'\n"
    "def test_b():\n    assert run({'x': 'b'}, None) == 'Caiu B'\n"
)


def recipe(**extra: Any) -> str:
    data = {"name": "hora certa", "description": "Diz a hora.", "steps": [{"tool": "get_time"}]}
    return "```json\n" + json.dumps({**data, **extra}) + "\n```"


WITH_CODE = recipe(
    name="sorteia {x}",
    steps=[{"tool": "acao_sorteio", "args": {"x": "{x}"}}],
    action={
        "name": "sorteio",
        "description": "Sorteia.",
        "params": [{"name": "x"}],
        "code": CODE,
        "tests": TESTS,
    },
)


class Teacher:
    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    async def __call__(self, rules: str, prompt: str) -> tuple[str, str]:
        self.prompts.append(prompt)
        assert "get_time" in rules
        return self.answers.pop(0), "claude_code"


async def start(tmp_path: Path, teacher: Teacher, *yes: bool, auto: bool) -> tuple[App, list[str]]:
    vault = tmp_path / "Cofre"
    vault.mkdir(exist_ok=True)
    settings = Settings.model_validate(
        {
            "policy": {"read_only_mode": False},
            "memory": {"enabled": False},
            "skills": {"vault": str(vault), "auto_activate": auto},
        }
    )
    app = await build_app(
        settings,
        confirmation=FakeConfirmation(yes),
        database_path=":memory:",
        data_dir=tmp_path / "dados",
        desktop=Desktop(),
        local_llm=FakeProvider([]),
        teacher=teacher,
        probe=FakeProbe(),
    )
    notices: list[str] = []

    async def heard(event: BackgroundNotice) -> None:
        notices.append(event.text)

    assert app.bus is not None and app.teacher is not None
    app.bus.subscribe(BackgroundNotice, heard)
    return app, notices


async def test_recipe_is_fixed_then_waits_for_approval(tmp_path: Path) -> None:
    bad = recipe(steps=[{"tool": "formatar_disco"}])
    teacher = Teacher(bad, recipe())
    app, notices = await start(tmp_path, teacher, True, auto=True)
    try:
        said = await app.agent.run_turn("Shiro, aprende a dizer a hora certa")
        assert said.tier is Tier.T0 and "Vou aprender" in said.text
        assert app.teacher is not None
        await app.teacher.wait()
        assert "não conheço" in teacher.prompts[1]
        assert "falta você aprovar" in notices[0]
        assert app.router.match_tier0("hora certa") is None

        approved = await app.agent.run_turn("aprova a habilidade hora certa")
        assert "Aprendi" in approved.text
        used = await app.agent.run_turn("hora certa")
        assert used.tier is Tier.T0 and used.calls[0].call.name == "get_time"
    finally:
        await app.aclose()
    home = tmp_path / "Cofre" / "Shiro"
    assert "status: ativa" in (home / "Skills" / "hora certa.md").read_text(encoding="utf-8")
    request = next((home / "Pedidos").glob("*.md")).read_text(encoding="utf-8")
    assert "status: aprendida" in request and "[[hora certa]]" in request


async def test_tested_code_is_used_without_asking(tmp_path: Path) -> None:
    app, notices = await start(tmp_path, Teacher(WITH_CODE), auto=True)
    try:
        await app.agent.run_turn("quero que você saiba sortear um nome")
        assert app.teacher is not None
        await app.teacher.wait()
        assert notices == ["Aprendi! É só falar “sorteia e o que você quiser”."]
        assert (await app.agent.run_turn("sorteia bia")).text == "Caiu BIA"
    finally:
        await app.aclose()

    # Continua valendo depois de reabrir, e esquecer apaga o código junto.
    app, _ = await start(tmp_path, Teacher(), auto=True)
    try:
        assert (await app.agent.run_turn("sorteia leo")).text == "Caiu LEO"
        assert app.teacher is not None
        assert (await app.teacher.forget("sorteia")).ok
        assert app.registry.get("acao_sorteio") is None
        assert not list((tmp_path / "dados" / "acoes").glob("sorteio*"))
    finally:
        await app.aclose()


async def test_by_default_new_code_also_waits(tmp_path: Path) -> None:
    app, notices = await start(tmp_path, Teacher(WITH_CODE), True, auto=False)
    try:
        await app.agent.run_turn("aprende a sortear um nome")
        assert app.teacher is not None
        await app.teacher.wait()
        assert "falta você aprovar" in notices[0]
        assert app.registry.get("acao_sorteio") is None
        assert "Aprendi" in (await app.agent.run_turn("aprova a habilidade")).text
        assert (await app.agent.run_turn("sorteia bia")).text == "Caiu BIA"
    finally:
        await app.aclose()


async def test_impossible_and_always_wrong(tmp_path: Path) -> None:
    unsafe = WITH_CODE.replace("return 'Caiu '", "open('x'); return 'Caiu '")
    app, notices = await start(
        tmp_path,
        Teacher('{"impossible": "precisa de uma senha"}', unsafe, unsafe, unsafe),
        auto=True,
    )
    try:
        assert app.teacher is not None
        app.teacher.start("entra no meu banco")
        await app.teacher.wait()
        app.teacher.start("lê meus arquivos")
        await app.teacher.wait()
        assert "precisa de uma senha" in notices[0]
        assert "não passou na conferência" in notices[1] and "open" in notices[1]
        assert app.registry.get("acao_sorteio") is None
    finally:
        await app.aclose()


@pytest.mark.parametrize(
    ("text", "tool"),
    [
        ("Shiro, aprende a ver o preço do dólar", "learn_skill"),
        ("quero que você saiba ligar a luz do quarto", "learn_skill"),
        ("aprenda como pausar o vídeo", "learn_skill"),
        ("aprova a habilidade preço do dólar", "approve_skill"),
        ("pode aprovar a habilidade nova", "approve_skill"),
        ("aprende que stim é steam", None),
        ("quero que você abra o Spotify", None),
        ("o que você aprendeu?", None),
    ],
)
def test_phrases(text: str, tool: str | None) -> None:
    calls = learning_rule(text)
    assert (calls[0][0] if calls else None) == tool
