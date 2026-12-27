"""A ligação com o editor: o que está aberto, a mudança esperando e os recados para ele."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from shiro.domain.editor.models import EditorState, Note
from shiro.domain.ids import uuid7

_ALIVE_S = 45.0  # o editor dá sinal de vida a cada 15 s
_RECENT_FOCUS_S = 300.0
_ANSWER_S = 6.0


@dataclass(frozen=True)
class Proposal:
    id: str
    client: str
    path: str
    name: str
    base: str
    text: str


class EditorSession:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._states: dict[str, tuple[EditorState, float]] = {}
        self._focused_at: dict[str, float] = {}
        self._queues: dict[str, asyncio.Queue[dict[str, Any]]] = {}
        self._answers: dict[str, asyncio.Future[str]] = {}
        self.proposal: Proposal | None = None
        self.accepted: Proposal | None = None
        self.on_state: Callable[[EditorState], None] | None = None

    # ------------------------------------------------------------ do editor para cá

    def update(self, state: EditorState) -> None:
        now = self._clock()
        self._states[state.client] = (state, now)
        if state.focused:
            self._focused_at[state.client] = now
        if self.on_state is not None:
            self.on_state(state)

    def leave(self, client: str) -> None:
        """A janela fechou ou a pasta deixou de ser liberada."""
        self._states.pop(client, None)
        self._focused_at.pop(client, None)
        if self.proposal is not None and self.proposal.client == client:
            self.proposal = None

    def current(self) -> EditorState | None:
        """A janela em uso: a que teve foco por último, se ainda estiver viva."""
        now = self._clock()
        alive = [s for s, at in self._states.values() if now - at < _ALIVE_S]
        if not alive:
            return None
        return max(alive, key=lambda s: self._focused_at.get(s.client, 0.0))

    def in_use(self) -> bool:
        """A pessoa está programando agora (ou estava há pouco)?"""
        state = self.current()
        if state is None:
            return False
        seen = self._focused_at.get(state.client)
        return seen is not None and self._clock() - seen < _RECENT_FOCUS_S

    # ------------------------------------------------------------ daqui para o editor

    def _queue(self, client: str) -> asyncio.Queue[dict[str, Any]]:
        return self._queues.setdefault(client, asyncio.Queue(maxsize=50))

    def send(self, client: str, command: dict[str, Any]) -> None:
        queue = self._queue(client)
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(command)

    async def commands(self, client: str, wait_s: float) -> list[dict[str, Any]]:
        """Recados para esta janela; espera um pouco se não houver nenhum."""
        queue = self._queue(client)
        try:
            found = [await asyncio.wait_for(queue.get(), wait_s)]
        except TimeoutError:
            return []
        while not queue.empty():
            found.append(queue.get_nowait())
        return found

    def propose(self, state: EditorState, text: str) -> Proposal:
        proposal = Proposal(uuid7(), state.client, state.path, state.name, state.text, text)
        self.proposal = proposal
        self.send(
            state.client,
            {
                "type": "propose",
                "id": proposal.id,
                "path": proposal.path,
                "base": proposal.base,
                "text": text,
            },
        )
        return proposal

    def annotate(self, state: EditorState, notes: tuple[Note, ...]) -> None:
        last = state.text.count("\n") + 1
        listed = [{"line": n.line, "text": n.text} for n in notes if 1 <= n.line <= last]
        if listed:
            self.send(state.client, {"type": "notes", "path": state.path, "notes": listed})

    def clear_notes(self, client: str) -> None:
        self.send(client, {"type": "clear_notes"})

    async def decide(self, accept: bool) -> str:
        """Aceita ou rejeita por voz; devolve o que o editor respondeu."""
        proposal = self.proposal
        if proposal is None:
            return "none"
        kind = "accept" if accept else "reject"
        return await self._ask_editor(proposal, kind)

    async def undo(self) -> str:
        proposal = self.accepted
        if proposal is None:
            return "none"
        return await self._ask_editor(proposal, "undo")

    async def _ask_editor(self, proposal: Proposal, kind: str) -> str:
        answer: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self._answers[proposal.id] = answer
        self.send(proposal.client, {"type": kind, "id": proposal.id})
        try:
            return await asyncio.wait_for(answer, _ANSWER_S)
        except TimeoutError:
            return "silence"
        finally:
            self._answers.pop(proposal.id, None)

    def answered(self, proposal_id: str, result: str) -> bool:
        """O editor aplicou, rejeitou ou recusou (também pelos botões de lá)."""
        known = [p for p in (self.proposal, self.accepted) if p and p.id == proposal_id]
        if not known:
            return False
        if result == "accepted":
            self.accepted = known[0]
        elif result == "undone":
            self.accepted = None
        if self.proposal is not None and self.proposal.id == proposal_id:
            self.proposal = None
        waiting = self._answers.get(proposal_id)
        if waiting is not None and not waiting.done():
            waiting.set_result(result)
        return True
