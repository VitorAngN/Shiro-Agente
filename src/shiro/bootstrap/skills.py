"""Montagem das habilidades (ADR-0025): o que pode virar passo e como cada passo é dito."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from shiro.application.registry import ToolRegistry
from shiro.application.skills.coach import SkillCoach
from shiro.application.skills.learning import Ask, SkillTeacher
from shiro.application.skills.service import Skills
from shiro.application.skills.tools import skill_tools, teaching_tools
from shiro.config.settings import SkillsSettings
from shiro.domain.models import RiskLevel
from shiro.domain.ports import Clock, Tool
from shiro.infrastructure.actions.workshop import GROUP, Workshop
from shiro.infrastructure.persistence.skill_notes import (
    VaultRequestLog,
    VaultSkillStore,
    find_vault,
)
from shiro.infrastructure.persistence.skills import SqliteSkillStore

log = logging.getLogger(__name__)

# Não viram passo: criar ou esquecer habilidades e lições (uma habilidade não cria outra).
_NOT_STEPS = frozenset({"skills", "learning", "telegram", "editor"})


def _usable(registry: ToolRegistry, name: str) -> bool:
    tool = registry.get(name)
    return (
        tool is not None
        and tool.spec.group not in _NOT_STEPS
        and tool.spec.risk is not RiskLevel.R4
    )


def step_check(registry: ToolRegistry) -> Any:
    def check(tool_name: str, args: dict[str, Any]) -> str | None:
        tool = registry.get(tool_name)
        if tool is None or not _usable(registry, tool_name):
            return "não conheço essa ação (use só as ferramentas da lista)"
        try:
            tool.spec.args_model.model_validate(args)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(p) for p in first["loc"]) or "argumentos"
            return f"{where}: {first['msg']}"
        return None

    return check


def step_words(registry: ToolRegistry) -> Any:
    def words(tool_name: str, args: dict[str, Any]) -> str:
        tool = registry.get(tool_name)
        if tool is None:
            return tool_name
        try:
            return tool.describe(tool.spec.args_model.model_validate(args))
        except Exception:  # só para mostrar: um passo com {x} pode não validar ainda
            return f"{tool_name} {args}"

    return words


def step_catalog(registry: ToolRegistry) -> str:
    """Lista curta para o modelo: nome(argumentos) de cada ação que pode virar passo."""
    parts: list[str] = []
    for name in registry.names():
        tool = registry.get(name)
        if tool is None or not _usable(registry, name):
            continue
        fields = ",".join(tool.spec.args_model.model_fields)
        parts.append(f"{name}({fields})")
    return "; ".join(parts)


@dataclass
class SkillSet:
    skills: Skills
    teacher: SkillTeacher | None
    problems: list[str]
    coach: SkillCoach


async def build_skills(
    settings: SkillsSettings,
    *,
    registry: ToolRegistry,
    database_store: SqliteSkillStore,
    clock: Clock,
    data_dir: Path,
    ask: Ask | None,
    notify: Callable[[str], Awaitable[None]],
) -> SkillSet:
    """Habilidades (no Obsidian ou no banco), as ações aprendidas e quem ensina."""
    vault, problem = find_vault(settings.vault)
    problems = [problem] if problem else []
    requests: VaultRequestLog | None = None
    if vault is None:
        skills = Skills(database_store, clock)
    else:
        home = vault / settings.folder
        notes = VaultSkillStore(home / "Skills")
        requests = VaultRequestLog(home / "Pedidos")
        await _move_to_vault(database_store, notes)
        skills = Skills(notes, clock, notes.poll)
        problems += notes.problems
    await skills.load()

    # O catálogo do modelo local não inclui as próprias ferramentas de habilidade.
    catalog = step_catalog(registry)
    check, words = step_check(registry), step_words(registry)

    def register(tool: Tool, keywords: tuple[str, ...]) -> None:
        registry.register(tool)
        registry.gate(GROUP, keywords)

    registry.gate(GROUP, ())
    workshop = Workshop(data_dir / "acoes", register, registry.unregister)
    problems += await workshop.load()
    teacher: SkillTeacher | None = None
    if ask is not None:
        teacher = SkillTeacher(
            skills,
            ask=ask,
            check=check,
            words=words,
            catalog=lambda: step_catalog(registry),
            notify=notify,
            clock=clock,
            workshop=workshop,
            requests=requests,
            auto_activate=settings.auto_activate,
        )
        for tool in teaching_tools(teacher):
            registry.register(tool)
    forget = teacher.forget if teacher is not None else None
    for tool in skill_tools(skills, check, words, catalog, forget):
        registry.register(tool)

    def group_of(name: str) -> str | None:
        tool = registry.get(name)
        return tool.spec.group if tool is not None else None

    coach = SkillCoach(
        skills,
        check=check,
        group_of=group_of,
        notify=notify,
        teacher=teacher,
        suggest=settings.suggest,
        repair=settings.repair,
    )
    return SkillSet(skills, teacher, problems, coach)


async def _move_to_vault(database: SqliteSkillStore, notes: VaultSkillStore) -> None:
    """Leva as habilidades do banco para o Obsidian, uma vez; a nota que já existe vence."""
    old = await database.all()
    if not old:
        return
    known = {skill.name for skill in await notes.all()}
    for skill in old:
        if skill.name not in known:
            await notes.put(skill)
        await database.remove(skill.name)
    log.info("habilidades: %d levadas para o Obsidian", len(old))
