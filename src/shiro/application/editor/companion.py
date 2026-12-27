"""Ela acompanhando em tempo real: avisa de erro novo e comenta nas pausas.

Tudo desligado até a pessoa pedir ("me avisa dos erros", "me acompanha"). Nada é dito
enquanto ela digita, o mesmo erro só é avisado uma vez e há um intervalo entre comentários.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from shiro.application.editor.coder import CodeAssistant
from shiro.application.editor.session import EditorSession
from shiro.domain.editor.models import EditorState, Problem
from shiro.domain.ports import LLMError

log = logging.getLogger(__name__)

_SAME_ERROR_S = 60.0  # digitando, um erro some e volta: não é novidade


class Companion:
    def __init__(
        self,
        session: EditorSession,
        coder: CodeAssistant,
        say: Callable[[str], Awaitable[None]],
        *,
        error_after_s: float = 5.0,
        comment_after_s: float = 8.0,
        comment_every_s: float = 45.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._coder = coder
        self._say = say
        self._error_after = error_after_s
        self._comment_after = comment_after_s
        self._comment_every = comment_every_s
        self._clock = clock
        self.talking = False  # modo programação: tudo que ele fala é sobre o código
        self.errors = False
        self.comments = False
        self._text: dict[str, str] = {}
        self._typed_at = 0.0
        self._first_seen: dict[tuple[str, str], float] = {}
        self._gone: dict[tuple[str, str], float] = {}
        self._told: set[tuple[str, str]] = set()
        self._looked: dict[str, str] = {}
        self._looked_at = float("-inf")
        self._said: list[str] = []
        self._task: asyncio.Task[None] | None = None
        session.on_state = self.see

    def see(self, state: EditorState) -> None:
        now = self._clock()
        before = self._text.get(state.path)
        self._text[state.path] = state.text
        if before is not None and before != state.text:
            self._typed_at = now
        present = {_key(state, p) for p in state.errors()}
        for key in present - self._first_seen.keys():
            self._first_seen[key] = now
            if now - self._gone.pop(key, float("-inf")) > _SAME_ERROR_S:
                self._told.discard(key)
        for key in [k for k in self._first_seen if k[0] == state.path and k not in present]:
            del self._first_seen[key]
            self._gone[key] = now

    def switch(self, *, errors: bool | None = None, comments: bool | None = None) -> None:
        if errors is not None:
            self.errors = errors
            self._told |= set(self._first_seen)  # o que já estava lá não é novidade
        if comments is not None:
            self.comments = comments
            state = self._session.current()
            if state is not None:
                self._looked[state.path] = state.text

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def aclose(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            try:
                await self.tick()
            except LLMError as exc:
                log.info("acompanhar: a IA não respondeu: %s", exc)
            except Exception:
                log.exception("acompanhar: erro inesperado")

    async def tick(self) -> None:
        if not (self.errors or self.comments) or self._session.proposal is not None:
            return
        state = self._session.current()
        if state is None or not self._session.in_use():
            return
        idle = self._clock() - self._typed_at
        if self.errors and idle >= 2.0 and await self._tell_error(state):
            return
        if self.comments and idle >= self._comment_after:
            await self._comment(state)

    async def _tell_error(self, state: EditorState) -> bool:
        now = self._clock()
        for problem in state.errors():
            key = _key(state, problem)
            if key in self._told or now - self._first_seen.get(key, now) < self._error_after:
                continue
            # Um erro costuma puxar outros: conta o primeiro e considera todos avisados.
            self._told |= {_key(state, p) for p in state.errors()}
            await self._say(await self._coder.explain_error(state, problem.line, problem.message))
            return True
        return False

    async def _comment(self, state: EditorState) -> None:
        now = self._clock()
        if (
            self._looked.get(state.path) == state.text
            or now - self._looked_at < self._comment_every
        ):
            return
        first_look = state.path not in self._looked
        self._looked[state.path] = state.text
        if first_look and self._typed_at <= 0.0:
            return  # só abriu o arquivo, ainda não escreveu nada
        self._looked_at = now
        said = await self._coder.comment(state, self._said)
        if said:
            self._said = [*self._said, said][-20:]
            await self._say(said)


def _key(state: EditorState, problem: Problem) -> tuple[str, str]:
    return state.path, problem.message
