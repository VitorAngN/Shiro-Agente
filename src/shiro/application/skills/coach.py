"""Aprender com a prática (ADR-0029): oferecer guardar o que deu certo e consertar o que falhou.

Escuta o fim de cada turno. Um pedido novo resolvido com vários passos vira uma oferta
("guarda isso"); uma habilidade que falhou vai para a IA professora, e o conserto espera
a aprovação da pessoa. Nada muda sozinho.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from shiro.application.skills.learning import SkillTeacher
from shiro.application.skills.service import Skills, StepCheck
from shiro.domain.events import TurnFinished
from shiro.domain.models import CallOutcome, ExecutedCall, Tier
from shiro.domain.skills.models import MAX_NAME_WORDS, MAX_STEPS
from shiro.domain.text import normalize

MIN_STEPS = 2
_FRESH_S = 900.0
_QUIET_S = 600.0  # entre uma oferta e outra: ajuda, não insistência
# Pedidos de um dia só: não viram habilidade ("anota a prova de amanhã").
_ONE_OFF = frozenset(
    {"activities", "memory", "learning", "skills", "files", "waits", "team", "editor"}
)
_PASSING = re.compile(r"timeout|demorou|connect|internet|network|429|50[0-4]", re.IGNORECASE)
_FIXABLE_BLOCKS = frozenset({"ferramenta desconhecida", "argumentos inválidos"})

type Calls = list[tuple[str, dict[str, object]]]


@dataclass(frozen=True)
class Recipe:
    name: str
    steps_json: str
    at: float


class SkillCoach:
    def __init__(
        self,
        skills: Skills,
        *,
        check: StepCheck,
        group_of: Callable[[str], str | None],
        notify: Callable[[str], Awaitable[None]],
        teacher: SkillTeacher | None = None,
        suggest: bool = True,
        repair: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._skills = skills
        self._check = check
        self._group_of = group_of
        self._notify = notify
        self._teacher = teacher if repair else None
        self._suggest = suggest
        self._clock = clock
        self._last: Recipe | None = None
        self._offered: set[tuple[str, ...]] = set()
        self._offered_at: float | None = None
        self._repaired: set[tuple[str, str]] = set()

    async def on_turn(self, event: TurnFinished) -> None:
        if event.result.tier is Tier.T0:
            self._look_for_failure(event)
        else:
            await self._look_for_recipe(event)

    # ------------------------------------------------------------ guardar o que deu certo

    async def _look_for_recipe(self, event: TurnFinished) -> None:
        calls = event.result.calls
        steps = [done for done in calls if done.had_effect]
        if not MIN_STEPS <= len(steps) <= MAX_STEPS or any(not c.result.ok for c in calls):
            return
        for done in steps:
            name = done.call.name
            if self._group_of(name) in _ONE_OFF or self._check(name, done.call.arguments):
                return
        recipe = Recipe(
            short_name(event.text),
            json.dumps(
                [{"tool": s.call.name, "args": s.call.arguments} for s in steps],
                ensure_ascii=False,
            ),
            self._clock(),
        )
        if not recipe.name:
            return
        self._last = recipe
        shape = tuple(s.call.name for s in steps)
        recent = self._offered_at is not None and recipe.at - self._offered_at < _QUIET_S
        if not self._suggest or shape in self._offered or recent:
            return
        self._offered.add(shape)
        self._offered_at = recipe.at
        await self._notify(
            f"Fiz isso em {len(steps)} passos. Se quiser que eu guarde como habilidade, "
            "diga “guarda isso como” e o nome."
        )

    def save_rule(self, text: str) -> Calls | None:
        """ "guarda isso como modo estudo": cria a habilidade (com confirmação) sem o modelo."""
        match = _SAVE.match(normalize(text))
        if match is None or self._last is None or self._clock() - self._last.at > _FRESH_S:
            return None
        name = match["name"] or self._last.name
        return [("create_skill", {"name": name, "steps_json": self._last.steps_json})]

    # ------------------------------------------------------------ consertar o que falhou

    def _look_for_failure(self, event: TurnFinished) -> None:
        if self._teacher is None:
            return
        failed = next((c for c in event.result.calls if _broken(c)), None)
        if failed is None:
            return
        skill = self._skills.matched(event.text)
        if skill is None or (skill.name, failed.call.name) in self._repaired:
            return
        self._repaired.add((skill.name, failed.call.name))
        self._teacher.repair(skill, f"{failed.call.name}: {failed.result.content[:500]}")


def _broken(done: ExecutedCall) -> bool:
    """Falhou por causa da receita? Recusa da pessoa e queda da internet não contam."""
    if done.result.ok or done.outcome is CallOutcome.DENIED:
        return False
    if done.outcome is CallOutcome.BLOCKED:
        return done.reason in _FIXABLE_BLOCKS
    return not _PASSING.search(done.result.content)


def short_name(text: str) -> str:
    words = _LEAD.sub("", normalize(text)).split()
    return " ".join(words[: min(MAX_NAME_WORDS, 5)])


_LEAD = re.compile(
    r"^(?:(?:ei|ok|oi|hey)\s+)?(?:shiro\s+)?(?:por favor\s+)?(?:(?:voce|vc)\s+)?(?:pode\s+)?"
)
_SAVE = re.compile(
    r"^(?:(?:ei|ok|oi|hey)\s+)?(?:shiro\s+)?(?:pode\s+)?"
    r"(?:guarda|guarde|guardar|salva|salve|salvar)\s+"
    r"(?:isso|esses\s+passos|o\s+que\s+(?:voce|vc)\s+fez)(?:\s+ai)?"
    r"(?:\s+como(?:\s+(?:uma\s+)?habilidade)?(?:\s+(?P<name>.+))?)?$"
)
