"""Ponte com um bot do Telegram: só o dono fala com a SHIRO por ele (ADR-0029).

O dono é quem mandar ao bot o código que a SHIRO mostra no PC ("pareia o Telegram").
Mensagem de qualquer outra pessoa, grupo ou canal é ignorada. Ação crítica continua sendo
confirmada só no PC.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from shiro.application.devices.confirmations import Pending, RemoteConfirmations
from shiro.domain.models import DecisionKind, RiskLevel, ToolResult
from shiro.domain.ports import ToolContext, ToolSpec
from shiro.domain.text import normalize
from shiro.domain.voice.speech import yes_or_no

log = logging.getLogger(__name__)

_CODE_S = 600.0
_CODE_TRIES = 5
_OLD_S = 300.0  # pedido mandado com o PC desligado não é executado horas depois
_MAX_TEXT = 2000


@dataclass(frozen=True)
class Incoming:
    user_id: int
    private: bool
    text: str
    sent_at: float  # segundos desde 1970


class TelegramError(Exception):
    """O Telegram não respondeu ou recusou o pedido (sem a chave do bot na mensagem)."""


class TelegramApi(Protocol):
    async def updates(self) -> list[Incoming]:
        """Espera mensagens novas (long polling)."""
        ...

    async def send(self, user_id: int, text: str) -> None: ...


class OwnerStore(Protocol):
    def load(self) -> int | None: ...

    def save(self, user_id: int) -> None: ...


class TelegramBridge:
    def __init__(
        self,
        api: TelegramApi,
        owner: OwnerStore,
        *,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._api = api
        self._store = owner
        self._owner = owner.load()
        self._clock = clock
        self._now = now
        self._code = ""
        self._code_until = 0.0
        self._tries = 0
        self._run: Callable[[str], Awaitable[str]] | None = None
        self._confirmations: RemoteConfirmations | None = None
        self._turn: asyncio.Task[None] | None = None
        self._sending: set[asyncio.Task[None]] = set()
        self._loop: asyncio.Task[None] | None = None

    @property
    def paired(self) -> bool:
        return self._owner is not None

    def new_code(self) -> str:
        self._code = f"{secrets.randbelow(10**8):08d}"
        self._code_until = self._clock() + _CODE_S
        self._tries = 0
        return self._code

    def start(
        self, run: Callable[[str], Awaitable[str]], confirmations: RemoteConfirmations | None
    ) -> None:
        self._run = run
        self._confirmations = confirmations
        if confirmations is not None:
            before = confirmations.listener

            def listen(pending: Pending) -> None:
                if before is not None:
                    before(pending)
                self._ask(pending)

            confirmations.listener = listen
        self._loop = asyncio.create_task(self._listen())

    async def aclose(self) -> None:
        tasks = [t for t in (self._loop, self._turn, *self._sending) if t is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def notify(self, text: str) -> None:
        """Avisos em segundo plano também chegam no celular."""
        if self._owner is not None:
            await self._send(self._owner, text)

    async def _listen(self) -> None:
        failures = 0
        while True:
            try:
                for message in await self._api.updates():
                    await self.receive(message)
                failures = 0
            except TelegramError as exc:
                failures += 1
                if failures in (1, 20):
                    log.warning("telegram: %s", exc)
                await asyncio.sleep(min(5 * failures, 60))
            except Exception:
                failures += 1
                log.exception("telegram: erro inesperado")
                await asyncio.sleep(min(5 * failures, 60))

    async def receive(self, message: Incoming) -> None:
        if not message.private or not message.text.strip():
            return
        if message.user_id != self._owner:
            await self._pair(message)
            return
        if self._now() - message.sent_at > _OLD_S:
            await self._send(message.user_id, "Eu estava desligada; manda de novo se ainda quiser.")
            return
        if await self._answered(message):
            return
        if self._turn is not None and not self._turn.done():
            await self._send(message.user_id, "Ainda estou no pedido anterior, só um instante.")
            return
        self._turn = asyncio.create_task(self._reply(message))

    async def _pair(self, message: Incoming) -> None:
        if not self._code or self._clock() > self._code_until or self._tries >= _CODE_TRIES:
            return  # sem código valendo, o bot nem responde a estranhos
        digits = re.sub(r"\D", "", message.text)
        if not digits:
            await self._send(message.user_id, "Manda o código de 8 números que apareceu no PC.")
            return
        self._tries += 1
        if not hmac.compare_digest(digits, self._code):
            return
        self._code = ""
        self._owner = message.user_id
        self._store.save(message.user_id)
        log.info("telegram: pareado")
        await self._send(message.user_id, "Pronto, sou eu! Pode pedir por aqui.")

    async def _reply(self, message: Incoming) -> None:
        if self._run is None:
            return
        try:
            text = await self._run(message.text.strip()[:_MAX_TEXT])
        except Exception:
            log.exception("telegram: o pedido caiu")
            text = "Deu um erro nesse pedido."
        await self._send(message.user_id, text)

    # ------------------------------------------------------------ confirmação

    def _busy(self) -> bool:
        return self._turn is not None and not self._turn.done()

    def _ask(self, pending: Pending) -> None:
        if self._owner is None or not self._busy():
            return  # a pergunta é de um pedido feito no PC ou no aplicativo
        if pending.kind is DecisionKind.CONFIRM_PHYSICAL:
            text = f"{pending.prompt} Essa eu só faço se você confirmar no PC."
        else:
            text = f"{pending.prompt} Responde sim ou não."
        task = asyncio.get_running_loop().create_task(self._send(self._owner, text))
        self._sending.add(task)
        task.add_done_callback(self._sending.discard)

    async def _answered(self, message: Incoming) -> bool:
        """Um "sim" ou "não" responde a pergunta aberta do pedido feito por aqui."""
        if self._confirmations is None or not self._busy():
            return False
        waiting = [
            p for p in self._confirmations.pending() if p.kind is not DecisionKind.CONFIRM_PHYSICAL
        ]
        answer = yes_or_no(message.text)
        if not waiting or answer is None:
            return False
        return self._confirmations.answer(waiting[-1].id, answer)

    async def _send(self, user_id: int, text: str) -> None:
        try:
            await self._api.send(user_id, text)
        except TelegramError as exc:
            log.warning("telegram: não consegui responder: %s", exc)


class _NoArgs(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PairTelegramTool:
    spec = ToolSpec(
        name="pair_telegram",
        description="Mostra o código para ligar o Telegram do usuário a você.",
        args_model=_NoArgs,
        risk=RiskLevel.R1,
        group="telegram",
    )

    def __init__(self, bridge: TelegramBridge) -> None:
        self._bridge = bridge

    def describe(self, args: BaseModel) -> str:
        return "ligar o Telegram"

    async def run(self, args: BaseModel, ctx: ToolContext) -> ToolResult:
        code = self._bridge.new_code()
        spoken = " ".join(code)
        return ToolResult.success(
            f"Manda este código para o seu bot em até 10 minutos: {code}",
            say=f"Manda este código para o seu bot em até 10 minutos: {spoken}",
        )


_PAIR = re.compile(
    r"^(?:(?:ei|ok|oi|hey)\s+)?(?:shiro\s+)?(?:quero\s+)?"
    r"(?:pareia|pareie|parear|conecta|conecte|conectar|liga|ligue|ligar)\s+(?:o\s+|no\s+|com\s+o\s+)?"
    r"(?:meu\s+)?telegram$"
)


def telegram_rule(text: str) -> list[tuple[str, dict[str, object]]] | None:
    return [("pair_telegram", {})] if _PAIR.match(normalize(text)) else None
