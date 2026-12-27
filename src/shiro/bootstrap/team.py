"""Montagem da equipe de agentes (ADR-0029)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

from shiro.application.skills.learning import Ask
from shiro.application.team.service import AgentTeam, Kind, Worker
from shiro.config.settings import Settings
from shiro.domain.ports import Clock
from shiro.infrastructure.llm.terminal import find_program
from shiro.infrastructure.persistence.skill_notes import find_vault
from shiro.infrastructure.persistence.team_notes import VaultTeamLog
from shiro.infrastructure.team.workers import (
    CodeWorker,
    Project,
    ResearchWorker,
    Searcher,
    describe_project,
)

log = logging.getLogger(__name__)


def build_team(
    settings: Settings,
    *,
    ask: Ask | None,
    searcher: Searcher | None,
    notify: Callable[[str], Awaitable[None]],
    clock: Clock,
    data_dir: Path,
) -> tuple[AgentTeam | None, list[str]]:
    team = settings.team
    if not team.enabled or ask is None:
        return None, []
    problems: list[str] = []
    projects: dict[str, Project] = {}
    for name, entry in team.projects.items():
        path = Path(entry.path).expanduser()
        if (path / ".git").exists():
            projects[name] = Project(path, entry.check)
        else:
            problems.append(f"equipe: o projeto {name} não é uma pasta com git")
    claude = settings.llm.cloud.claude_code
    program = find_program(claude.command)
    workers: dict[Kind, Worker] = {}
    if program is not None or searcher is not None:
        workers["pesquisa"] = ResearchWorker(program, searcher, model=claude.model)
    if program is not None and projects:
        workers["codigo"] = CodeWorker(
            program,
            projects,
            data_dir / "equipe",
            model=claude.model,
            timeout_s=team.timeout_s,
        )
    if not workers:
        return None, problems
    vault, _problem = find_vault(settings.skills.vault)
    about = {name: describe_project(p.path) for name, p in projects.items()}
    built = AgentTeam(
        ask=ask,
        workers=workers,
        projects=about if "codigo" in workers else {},
        notify=notify,
        clock=clock,
        teams=VaultTeamLog(vault / settings.skills.folder / "Equipe") if vault else None,
        parallel=team.parallel,
    )
    return built, problems
