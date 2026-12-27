"""Habilidades: criar, achar pelo que foi dito, listar e esquecer (ADR-0025)."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from typing import Any

from shiro.domain.models import ToolResult
from shiro.domain.ports import Clock
from shiro.domain.skills.models import (
    ACTIVE,
    MAX_NAME_WORDS,
    MAX_SKILLS,
    MAX_STEPS,
    SLOT,
    WAITING,
    Skill,
    SkillStep,
    SkillStore,
)
from shiro.domain.text import normalize

log = logging.getLogger(__name__)

type Calls = list[tuple[str, dict[str, object]]]
type StepCheck = Callable[[str, dict[str, Any]], str | None]
"""Devolve o problema do passo (ferramenta inexistente, argumento errado) ou ``None``."""
type StepWords = Callable[[str, dict[str, Any]], str]
"""Frase curta de um passo, para mostrar na confirmação ("abrir o Spotify")."""

_CALL = re.compile(r"^(?:(?:ei|ok|hey|oi)\s+)?(?:shiro\s+)?")
_RUN = re.compile(
    r"^(?:(?:faz|faca|fazer|executa|execute|roda|rode|ativa|ative|usa|use)\s+)?"
    r"(?:(?:a|o)\s+)?(?:habilidade\s+)?"
)
_POLITE = re.compile(r"\s+(?:por favor|pf|pfv|pra mim)$")


def skill_key(name: str) -> str:
    """Nome normalizado, preservando o ``{x}`` do fim."""
    slot = name.strip().endswith(SLOT)
    plain = normalize(name.strip().removesuffix(SLOT))
    return f"{plain} {SLOT}" if slot else plain


def parse_steps(steps_json: str) -> tuple[SkillStep, ...] | str:
    """Os passos de uma habilidade em JSON, ou o que está errado neles."""
    try:
        raw = json.loads(steps_json)
    except json.JSONDecodeError:
        return 'Os passos precisam ser JSON: [{"tool": "...", "args": {...}}].'
    if not isinstance(raw, list) or not raw:
        return "A habilidade precisa de pelo menos um passo."
    if len(raw) > MAX_STEPS:  # pyright: ignore[reportUnknownArgumentType]
        return f"No máximo {MAX_STEPS} passos por habilidade."
    steps: list[SkillStep] = []
    for index, item in enumerate(raw, start=1):  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
        if not isinstance(item, dict) or not isinstance(item.get("tool"), str):  # pyright: ignore[reportUnknownMemberType]
            return f'O passo {index} precisa de "tool".'
        args = item.get("args") or {}  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if not isinstance(args, dict):
            return f"Os argumentos do passo {index} precisam ser um objeto."
        steps.append(SkillStep(str(item["tool"]), dict(args)))  # pyright: ignore[reportUnknownArgumentType]
    return tuple(steps)


class Skills:
    """``poll``: habilidades relidas, se alguém as mudou por fora (notas do Obsidian)."""

    def __init__(
        self,
        store: SkillStore,
        clock: Clock,
        poll: Callable[[], list[Skill] | None] | None = None,
    ) -> None:
        self._store = store
        self._poll = poll
        self._clock = clock
        self._skills: dict[str, Skill] = {}

    async def load(self) -> None:
        self._skills = {skill.name: skill for skill in await self._store.all()}

    def _refresh(self) -> None:
        if self._poll is None:
            return
        try:
            changed = self._poll()
        except OSError:  # pasta fora do ar: segue com o que já leu
            log.warning("não consegui reler as habilidades", exc_info=True)
            return
        if changed is not None:
            self._skills = {skill.name: skill for skill in changed}

    def get(self, name: str) -> Skill | None:
        """A habilidade pelo nome falado, em qualquer status."""
        self._refresh()
        key = skill_key(name)
        found = key if key in self._skills else _closest_key(key, self._skills)
        return self._skills[found] if found is not None else None

    def waiting(self) -> list[Skill]:
        self._refresh()
        found = [s for s in self._skills.values() if s.status == WAITING]
        return sorted(found, key=lambda s: s.created_at)

    def all(self) -> list[Skill]:
        self._refresh()
        return list(self._skills.values())

    # ------------------------------------------------------------ criar

    def parse(self, name: str, description: str, steps_json: str, check: StepCheck) -> Skill | str:
        """A habilidade pronta para gravar, ou o motivo de não dar."""
        key = skill_key(name)
        if not key.replace(SLOT, "").strip():
            return "Faltou o nome da habilidade (o que você vai falar para usar)."
        if len(key.split()) > MAX_NAME_WORDS:
            return f"O nome precisa ter até {MAX_NAME_WORDS} palavras."
        steps = parse_steps(steps_json)
        if isinstance(steps, str):
            return steps
        for index, step in enumerate(steps, start=1):
            problem = check(step.tool, step.filled("teste"))
            if problem:
                return f"Passo {index} ({step.tool}): {problem}"
        uses_slot = any(SLOT in json.dumps(s.args, ensure_ascii=False) for s in steps)
        if uses_slot and not key.endswith(SLOT):
            return "Os passos usam {x}, então o nome precisa terminar com {x}."
        if key not in self._skills and len(self._skills) >= MAX_SKILLS:
            return "Já tenho habilidades demais; peça para eu esquecer alguma."
        return Skill(key, " ".join(description.split())[:200], steps, self._clock.now())

    async def store(self, skill: Skill) -> None:
        await self._store.put(skill)
        self._skills[skill.name] = skill

    async def save(self, skill: Skill) -> ToolResult:
        await self.store(skill)
        spoken = skill.name.replace(SLOT, "e o que você quiser")
        message = f"Aprendi a habilidade “{skill.name}”. É só falar “{spoken}”."
        return ToolResult(ok=True, content=message, say=message)

    # ------------------------------------------------------------ usar

    def match(self, text: str) -> Calls | None:
        """Os passos da habilidade que o pedido chama, já com o ``{x}`` trocado."""
        found = self._find(text)
        if found is None:
            return None
        skill, rest = found
        return [(step.tool, step.filled(rest)) for step in skill.steps]

    def matched(self, text: str) -> Skill | None:
        """A habilidade que o pedido chama."""
        found = self._find(text)
        return found[0] if found is not None else None

    def _find(self, text: str) -> tuple[Skill, str] | None:
        self._refresh()
        if not self._skills:
            return None
        command = _POLITE.sub("", _CALL.sub("", normalize(text))).strip()
        bare = _RUN.sub("", command, count=1).strip()
        for spoken in dict.fromkeys((command, bare)):
            exact = self._skills.get(spoken)
            if exact is not None and exact.status == ACTIVE and not exact.has_slot:
                return exact, ""
        best: tuple[int, Skill, str] | None = None
        for skill in self._skills.values():
            if not skill.has_slot or skill.status != ACTIVE:
                continue
            for spoken in (command, bare):
                if spoken.startswith(skill.prefix + " ") and len(skill.prefix) > len(
                    best[1].prefix if best else ""
                ):
                    rest = _original_rest(text, len(skill.prefix.split()) + _lead(spoken, command))
                    best = (len(skill.prefix), skill, rest)
        if best is None or not best[2]:
            return None
        return best[1], best[2]

    # ------------------------------------------------------------ listar e esquecer

    async def forget(self, name: str) -> ToolResult:
        self._refresh()
        key = skill_key(name)
        found = key if key in self._skills else _closest_key(key, self._skills)
        if found is None:
            return ToolResult.failure(f"Não tenho nenhuma habilidade “{name}”.")
        await self._store.remove(found)
        del self._skills[found]
        return ToolResult(
            ok=True, content=f"Esqueci “{found}”.", say=f"Esqueci a habilidade {found}."
        )

    def describe(self, words: StepWords) -> ToolResult:
        self._refresh()
        if not self._skills:
            return ToolResult(
                ok=True, content="Ainda não tenho habilidades.", say="Ainda não tenho habilidades."
            )
        shown = [(s, "" if s.status == ACTIVE else f" ({s.status})") for s in self._skills.values()]
        lines = [
            f"- {s.name}{mark}: " + "; ".join(words(step.tool, step.args) for step in s.steps)
            for s, mark in shown
        ]
        names = ", ".join(s.name.replace(SLOT, "...") + mark for s, mark in shown)
        return ToolResult(ok=True, content="\n".join(lines), say=f"Sei fazer: {names}.")


def _lead(spoken: str, command: str) -> int:
    """Quantas palavras do começo ("faz a habilidade") ficaram de fora em ``spoken``."""
    return len(command.split()) - len(spoken.split())


def _original_rest(text: str, skip_words: int) -> str:
    """O resto da frase como foi dito (com acentos), depois das palavras do nome."""
    words = _CALL_WORDS.sub("", text.strip()).split()
    return " ".join(words[skip_words:]).strip(" .,;!?")


_CALL_WORDS = re.compile(r"^(?:(?:ei|ok|hey|oi)[,\s]+)?(?:shiro[,\s]+)?", re.IGNORECASE)


def _closest_key(key: str, skills: dict[str, Skill]) -> str | None:
    plain = key.replace(SLOT, "").strip()
    for name in skills:
        if name.replace(SLOT, "").strip() == plain:
            return name
    return None


def steps_preview(skill: Skill, words: StepWords) -> str:
    return "; ".join(f"{i}) {words(s.tool, s.args)}" for i, s in enumerate(skill.steps, start=1))
