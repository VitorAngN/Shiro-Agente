"""Divide um pedido em tarefas, roda em paralelo e junta os resultados (ADR-0029).

Quem planeja é a IA da fila de professores. Cada tarefa é de pesquisa (só lê a internet)
ou de código (mexe numa cópia separada do projeto e entrega num ramo do git). Nada é
juntado ao projeto nem enviado: a pessoa revisa.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from shiro.application.skills.learning import Ask
from shiro.domain.models import ToolResult
from shiro.domain.ports import Clock, LLMError

log = logging.getLogger(__name__)

MAX_TASKS = 4

type Kind = Literal["pesquisa", "codigo"]


class Task(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    title: str = Field(min_length=1, max_length=80)
    kind: Kind
    project: str = ""
    instructions: str = Field(min_length=1, max_length=4000)


@dataclass(frozen=True)
class Outcome:
    ok: bool
    summary: str
    """Uma ou duas frases, para falar."""
    details: str = ""
    agent: str = ""


@dataclass
class Job:
    task: Task
    state: str = "na fila"
    outcome: Outcome | None = None


@dataclass
class Team:
    request: str
    created: datetime
    jobs: list[Job] = field(default_factory=list[Job])


class Worker(Protocol):
    async def run(self, task: Task) -> Outcome: ...


class TeamLog(Protocol):
    async def write(self, team: Team) -> None: ...


def plan_rules(projects: Mapping[str, str]) -> str:
    listed = "; ".join(f"{name}: {about or 'sem descrição'}" for name, about in projects.items())
    return (
        "Você divide um pedido entre agentes que trabalham em paralelo, sem se falar. Responda "
        "só com um objeto JSON:\n"
        '{"tasks": [{"title": "...", "kind": "pesquisa", "project": "", "instructions": "..."}]}\n'
        f"De 1 a {MAX_TASKS} tarefas; use o mínimo que resolve. Uma tarefa não pode depender do "
        "resultado de outra.\n"
        'kind "pesquisa": só lê a internet e devolve um resumo com fontes.\n'
        'kind "codigo": muda arquivos de um projeto; project é obrigatório e é um destes: '
        f"{listed or 'nenhum configurado (não use codigo)'}.\n"
        "instructions: completas, em português, com tudo que o agente precisa saber, porque ele "
        "não vê o pedido original."
    )


class AgentTeam:
    def __init__(
        self,
        *,
        ask: Ask,
        workers: Mapping[Kind, Worker],
        projects: Mapping[str, str],
        notify: Callable[[str], Awaitable[None]],
        clock: Clock,
        teams: TeamLog | None = None,
        parallel: int = 2,
    ) -> None:
        self._ask = ask
        self._workers = workers
        self._projects = projects
        self._notify = notify
        self._clock = clock
        self._log = teams
        self._parallel = parallel
        self._running: asyncio.Task[None] | None = None
        self.team: Team | None = None

    @property
    def busy(self) -> bool:
        return self._running is not None and not self._running.done()

    def start(self, request: str) -> ToolResult:
        if self.busy:
            return ToolResult.failure(
                "A equipe já está trabalhando. Diga “como está a equipe” ou “para a equipe”."
            )
        self.team = Team(request, self._clock.now())
        self._running = asyncio.create_task(self._work(self.team))
        said = "Vou dividir isso entre os agentes e te aviso quando terminar."
        return ToolResult.success(said, say=said)

    def status(self) -> ToolResult:
        team = self.team
        if team is None:
            return _said("Nenhuma equipe trabalhou ainda.")
        if not team.jobs:
            return _said("A equipe ainda está dividindo as tarefas." if self.busy else _GAVE_UP)
        lines = [f"{job.task.title}: {job.state}" for job in team.jobs]
        return _said(". ".join(lines) + ".")

    async def stop(self) -> ToolResult:
        if not self.busy or self._running is None:
            return _said("A equipe não está trabalhando agora.")
        self._running.cancel()
        await asyncio.gather(self._running, return_exceptions=True)
        return _said("Parei a equipe.")

    async def aclose(self) -> None:
        await self.stop()

    async def wait(self) -> None:
        """Espera a equipe terminar (testes)."""
        if self._running is not None:
            await self._running

    async def _work(self, team: Team) -> None:
        try:
            team.jobs = [Job(task) for task in await self._plan(team.request)]
        except LLMError as exc:
            log.warning("equipe: não consegui planejar: %s", exc)
            await self._notify("Não consegui falar com a IA que divide as tarefas.")
            return
        if not team.jobs:
            await self._notify(_GAVE_UP)
            return
        gate = asyncio.Semaphore(self._parallel)
        try:
            async with asyncio.TaskGroup() as group:
                for job in team.jobs:
                    group.create_task(self._run(job, gate))
        except asyncio.CancelledError:
            for job in team.jobs:
                if job.outcome is None:
                    job.state = "cancelada"
            await self._save(team)
            raise
        await self._save(team)
        await self._notify(report(team))

    async def _run(self, job: Job, gate: asyncio.Semaphore) -> None:
        async with gate:
            job.state = "trabalhando"
            try:
                job.outcome = await self._workers[job.task.kind].run(job.task)
            except LLMError as exc:
                job.outcome = Outcome(False, f"não consegui: {exc}")
            except Exception:
                log.exception("equipe: a tarefa %r caiu", job.task.title)
                job.outcome = Outcome(False, "deu um erro inesperado")
            job.state = "pronta" if job.outcome.ok else "falhou"

    async def _save(self, team: Team) -> None:
        if self._log is None:
            return
        try:
            await self._log.write(team)
        except OSError:
            log.warning("equipe: não gravei no Obsidian", exc_info=True)

    async def _plan(self, request: str) -> list[Task]:
        prompt = f"Pedido: {request}"
        for _ in range(2):
            answer, _source = await self._ask(plan_rules(self._projects), prompt)
            tasks = self._read(answer)
            if not isinstance(tasks, str):
                return tasks
            log.info("equipe: plano recusado: %s", tasks)
            prompt = f"Pedido: {request}\n\nSua resposta anterior tinha um problema: {tasks}"
        return []

    def _read(self, answer: str) -> list[Task] | str:
        start, end = answer.find("{"), answer.rfind("}")
        try:
            data: Any = json.loads(answer[start : end + 1])
            listed = cast("list[Any]", data["tasks"])
            tasks = [Task.model_validate(item) for item in listed]
        except (ValueError, KeyError, TypeError, ValidationError) as exc:
            return f"JSON inválido ({type(exc).__name__})"
        if not 1 <= len(tasks) <= MAX_TASKS:
            return f"precisa ter de 1 a {MAX_TASKS} tarefas"
        for task in tasks:
            if task.kind not in self._workers:
                return f"não há agente para {task.kind}"
            if task.kind == "codigo" and task.project not in self._projects:
                return f"projeto desconhecido: {task.project or 'vazio'}"
        return tasks


_GAVE_UP = "Não consegui dividir esse pedido entre os agentes. Tenta explicar de outro jeito."


def _said(text: str) -> ToolResult:
    return ToolResult.success(text, say=text)


def report(team: Team) -> str:
    done = sum(1 for job in team.jobs if job.outcome and job.outcome.ok)
    parts = [f"A equipe terminou: {done} de {len(team.jobs)} deram certo."]
    parts += [f"{j.task.title}: {j.outcome.summary}" for j in team.jobs if j.outcome is not None]
    return " ".join(part if part.endswith((".", "!", "?")) else part + "." for part in parts)
