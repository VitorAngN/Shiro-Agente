"""Equipe de agentes: plano, trabalho em paralelo, relatório e parada."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from shiro.application.team.service import AgentTeam, Outcome, Task
from shiro.application.team.tools import team_rule
from shiro.domain.ports import LLMError
from shiro.infrastructure.persistence.team_notes import VaultTeamLog
from tests.fakes.agent import FixedClock


def plan(*tasks: tuple[str, str, str]) -> str:
    listed = [
        {"title": t, "kind": k, "project": p, "instructions": f"faça {t}"} for t, k, p in tasks
    ]
    return "Claro!\n" + json.dumps({"tasks": listed})


class Worker:
    def __init__(self) -> None:
        self.now = self.most = 0

    async def run(self, task: Task) -> Outcome:
        self.now += 1
        self.most = max(self.most, self.now)
        await asyncio.sleep(0.01)
        self.now -= 1
        if task.title == "quebra":
            raise RuntimeError
        if task.title == "cota":
            raise LLMError("cota esgotada")
        return Outcome(True, f"{task.title} feito.", "detalhes", "claude_code")


def team(tmp_path: Path, *answers: str) -> tuple[AgentTeam, Worker, list[str]]:
    script, notices, worker = list(answers), [], Worker()  # type: ignore[var-annotated]
    said: list[str] = notices  # pyright: ignore[reportUnknownVariableType]

    async def ask(_rules: str, _prompt: str) -> tuple[str, str]:
        return script.pop(0), "claude_code"

    async def notify(text: str) -> None:
        said.append(text)

    built = AgentTeam(
        ask=ask,
        workers={"pesquisa": worker, "codigo": worker},
        projects={"site": "um site"},
        notify=notify,
        clock=FixedClock(),
        teams=VaultTeamLog(tmp_path),
        parallel=2,
    )
    return built, worker, said


async def test_runs_in_parallel_and_one_failure_does_not_stop_the_rest(tmp_path: Path) -> None:
    group, worker, said = team(
        tmp_path,
        plan(
            ("a", "pesquisa", ""),
            ("quebra", "pesquisa", ""),
            ("cota", "pesquisa", ""),
            ("d", "codigo", "site"),
        ),
    )
    assert group.start("faz tudo").ok
    assert not group.start("outra coisa").ok
    await group.wait()
    assert worker.most == 2
    assert said[0].startswith("A equipe terminou: 2 de 4 deram certo. a: a feito.")
    assert "cota esgotada" in said[0]
    assert "quebra: falhou" in (group.status().say or "")
    note = next(iter(await asyncio.to_thread(lambda: list(tmp_path.glob("*.md")))))
    assert "## d" in note.read_text(encoding="utf-8")


async def test_bad_plan_is_asked_again_then_given_up(tmp_path: Path) -> None:
    group, worker, said = team(tmp_path, plan(("x", "codigo", "banco")), "não sei")
    group.start("mexe no banco")
    await group.wait()
    assert worker.most == 0 and "Não consegui dividir" in said[0]


async def test_stop_cancels_everyone(tmp_path: Path) -> None:
    group, _worker, said = team(tmp_path, plan(("a", "pesquisa", "")))
    group.start("pesquisa")
    await asyncio.sleep(0.005)
    assert "Parei" in ((await group.stop()).say or "")
    assert said == [] and not group.busy
    assert "não está" in ((await group.stop()).say or "")


@pytest.mark.parametrize(
    ("text", "tool"),
    [
        ("Shiro, monta uma equipe para pesquisar placas de vídeo", "start_team"),
        ("coloca os agentes para arrumar o site e pesquisar preços", "start_team"),
        ("divide isso entre os agentes: pesquisa X e arruma Y", "start_team"),
        ("como está a equipe?", "team_status"),
        ("para a equipe", "stop_team"),
        ("para de ler", None),
        ("quem ganhou, a equipe do Brasil?", None),
    ],
)
def test_phrases(text: str, tool: str | None) -> None:
    calls = team_rule(text)
    assert (calls[0][0] if calls else None) == tool
