"""Modo voz: falar com a SHIRO por atalho de teclado (``shiro voice``, marco 1b).

Fluxo de uma interação:

1. atalho (ou Enter no terminal) → bipe de "ouvindo";
2. o Silero VAD decide quando a frase terminou → Whisper transcreve;
3. o agente responde (Tier 0, modelo local ou nuvem);
4. a resposta é falada frase a frase: a próxima é sintetizada enquanto a atual toca.

O atalho de parar silencia a SHIRO e encerra a escuta na hora, mas **nunca**
cancela uma ação no meio: se o agente já está executando, ele termina e a
resposta só não é falada.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from enum import Enum
from typing import TextIO

from shiro.application.voice.listening import ListenControl, record_utterance
from shiro.domain.models import AgentResult, DecisionKind
from shiro.domain.ports import ConfirmationChannel
from shiro.domain.voice.audio import Audio, Cues
from shiro.domain.voice.endpointing import EndpointConfig
from shiro.domain.voice.ports import Microphone, Player, SpeechDetector, SpeechToText, TextToSpeech
from shiro.domain.voice.speech import for_speech, sentences, yes_or_no
from shiro.interfaces.text.session import describe_result
from shiro.interfaces.text.theme import Theme

_EXIT = {"sair", "exit", "quit", "tchau"}
_STOP = {"p", "parar", "para", "stop"}

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Trigger:
    kind: str  # "talk" | "stop" | "quit" | "text" (digitado) | "voice" (falado com "Ei, Shiro")
    text: str = ""


class TriggerSource:
    """Junta várias fontes de gatilho (atalhos globais, terminal) numa fila só."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[Trigger] = asyncio.Queue()
        self._tasks: list[asyncio.Task[None]] = []

    def put(self, trigger: Trigger) -> None:
        self._queue.put_nowait(trigger)

    def add(self, next_action: Callable[[], Awaitable[str]]) -> None:
        async def forward() -> None:
            while True:
                self.put(Trigger(await next_action()))

        self._tasks.append(asyncio.create_task(forward()))

    def add_terminal(self, reader: Callable[[], str]) -> None:
        """Enter fala, "p" para, "sair" encerra; qualquer outro texto vai direto ao agente."""

        async def forward() -> None:
            while True:
                try:
                    line = (await asyncio.to_thread(reader)).strip()
                except (EOFError, KeyboardInterrupt):
                    self.put(Trigger("quit"))
                    return
                lowered = line.casefold()
                if not line:
                    self.put(Trigger("talk"))
                elif lowered in _EXIT:
                    self.put(Trigger("quit"))
                    return
                elif lowered in _STOP:
                    self.put(Trigger("stop"))
                else:
                    self.put(Trigger("text", line))

        self._tasks.append(asyncio.create_task(forward()))

    async def next(self) -> Trigger:
        return await self._queue.get()

    def wake(self) -> None:
        """Palavra de ativação ouvida: começar a ouvir o pedido (``WakeEvents``)."""
        self.put(Trigger("talk"))

    def command(self, text: str) -> None:
        """Palavra de ativação com o pedido junto (``WakeEvents``)."""
        self.put(Trigger("voice", text))

    def talking(self) -> bool:
        """A conversa aberta existe só no motor (ADR-0031)."""
        return False

    def spoken(self, text: str) -> None:
        return None

    async def aclose(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task


class Phase(Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"


class VoiceSession:
    def __init__(
        self,
        *,
        run_turn: Callable[[str], Awaitable[AgentResult]],
        stt: SpeechToText,
        tts: TextToSpeech,
        player: Player,
        microphone: Microphone,
        detector: SpeechDetector,
        listen: EndpointConfig,
        cues: Cues,
        name: str,
        volume: float = 1.0,
        verbose: bool = False,
        theme: Theme | None = None,
        out: TextIO | None = None,
        follow_up_s: float = 0.0,
        on_phase: Callable[[Phase], None] | None = None,
        on_cut: Callable[[AgentResult, str], None] | None = None,
    ) -> None:
        """``follow_up_s``: depois de responder, continua ouvindo por esse tempo sem
        precisar do atalho ("janela de continuação"); 0 desliga.
        ``on_phase``: avisado a cada mudança de fase (ícone da bandeja).
        ``on_cut``: a resposta foi interrompida; recebe o que faltou falar."""
        self._on_cut = on_cut
        self.unsaid = ""
        self.speech = ""  # o que está sendo falado agora
        self._spoken: list[str] = []
        self._spoken_at = float("-inf")
        self._on_phase = on_phase
        self._phase = Phase.IDLE
        self._follow_up_s = follow_up_s
        self._run_turn = run_turn
        self._stt = stt
        self._tts = tts
        self._player = player
        self._microphone = microphone
        self._detector = detector
        self._listen = listen
        self._cues = cues
        self._name = name
        self._volume = volume
        self._verbose = verbose
        self.theme = theme or Theme(color=False)
        self._out = out or sys.stdout
        self._control: ListenControl | None = None
        self._muted = False
        self._current: asyncio.Task[None] | None = None
        self._notices: list[str] = []

    @property
    def phase(self) -> Phase:
        return self._phase

    @phase.setter
    def phase(self, value: Phase) -> None:
        if value is not self._phase:
            self._phase = value
            if self._on_phase is not None:
                self._on_phase(value)

    @property
    def idle(self) -> bool:
        return self._phase is Phase.IDLE and (self._current is None or self._current.done())

    # ------------------------------------------------------------------ laço

    async def run(self, triggers: TriggerSource) -> None:
        while True:
            trigger = await triggers.next()
            if trigger.kind == "quit":
                self.interrupt()
                await self._wait_current()
                return
            if trigger.kind == "stop":
                self.interrupt()
            elif trigger.kind == "talk":
                await self._on_talk()
            elif trigger.kind == "text":
                await self._start(self.interaction(trigger.text))
            elif trigger.kind == "voice":
                await self._start(self.interaction(trigger.text, spoken=True))

    async def _on_talk(self) -> None:
        if self.phase is Phase.LISTENING and self._control is not None:
            self._control.finish.set()  # segundo toque: terminei de falar
            return
        if self.phase is Phase.THINKING:
            self.print(self.theme.meta("(ainda pensando no pedido anterior)"))
            return
        if self.phase is Phase.SPEAKING:
            self.interrupt()  # interromper a SHIRO para falar de novo
            await self._wait_current()
        await self._start(self.interaction())

    async def _start(self, work: Awaitable[None]) -> None:
        await self._wait_current()
        self._muted = False

        async def guarded() -> None:
            try:
                await work
            except Exception as exc:
                self.print(self.theme.meta(f"(erro na voz: {type(exc).__name__}: {exc})"))
            finally:
                self.phase = Phase.IDLE
                await self._flush_notices()

        self._current = asyncio.create_task(guarded())

    async def _wait_current(self) -> None:
        if self._current is not None and not self._current.done():
            with contextlib.suppress(asyncio.CancelledError):
                await self._current

    def interrupt(self) -> None:
        """Para de falar e de ouvir. Uma ação em andamento termina, mas não é falada."""
        self._muted = True
        self._player.stop()
        if self._control is not None:
            self._control.cancel.set()

    # ------------------------------------------------------------------ interação

    async def interaction(self, typed: str | None = None, *, spoken: bool = False) -> None:
        """Um pedido completo. ``typed``: texto já pronto (digitado, ou falado com "Ei, Shiro")."""
        text = typed if typed is not None else await self.listen()
        rounds = 0
        while text:
            if typed is None or spoken:
                self.print(f"{self.theme.user_prompt()}{text}")
            if spoken and rounds == 0:
                await self._player.play(self._cues.done)  # "entendi", antes de pensar
            self.phase = Phase.THINKING
            result = await self._run_turn(text)
            self.print(self.theme.assistant(self._name, result.text))
            if self._verbose:
                self.print(self.theme.meta(describe_result(result)))
            finished = await self.answer(result)
            rounds += 1
            if not finished or self._follow_up_s <= 0 or rounds >= 5:
                return
            # Janela de continuação: ouve mais um pedido sem precisar chamar de novo.
            text = await self.listen(start_timeout_s=self._follow_up_s, quiet=True)
            typed, spoken = None, False

    async def listen(
        self, *, start_timeout_s: float | None = None, quiet: bool = False
    ) -> str | None:
        """Bipe, escuta uma frase e transcreve. ``None`` se não houve fala útil.

        ``quiet``: sem bipe de erro quando ninguém fala (janela de continuação).
        """
        self._muted = False
        self.phase = Phase.LISTENING
        self._control = ListenControl()
        config = self._listen
        if start_timeout_s is not None:
            config = replace(config, start_timeout_s=start_timeout_s)
        started = time.monotonic()
        try:
            await self._player.play(self._cues.listening)
            beeped = time.monotonic()
            audio = await record_utterance(self._microphone, self._detector, config, self._control)
            cancelled = self._control.cancel.is_set()
        finally:
            self._control = None
            self.phase = Phase.IDLE
        recorded = time.monotonic()
        if cancelled:
            return None
        if audio is None:
            if not quiet:
                self.print(self.theme.meta("(não ouvi nada)"))
                await self._player.play(self._cues.error)
            return None
        await self._player.play(self._cues.done)
        transcript = await self._stt.transcribe(audio)
        _log.info(
            "escuta: bipe %.1f s, gravação %.1f s (fala %.1f s), transcrição %.1f s",
            beeped - started,
            recorded - beeped,
            audio.duration,
            transcript.latency_ms / 1000,
        )
        if self._verbose:
            seconds = f"{transcript.latency_ms / 1000:.2f}".replace(".", ",")
            self.print(self.theme.meta(f"[fala {audio.duration:.1f} s · transcrição {seconds} s]"))
        if not transcript.text:
            self.print(self.theme.meta("(não entendi)"))
            await self._player.play(self._cues.error)
            return None
        return transcript.text

    async def acknowledge(self) -> None:
        """Bipe curto: ouviu e vai responder."""
        await self._player.play(self._cues.done)

    def recent_speech(self, within_s: float = 6.0) -> str:
        """O que ela fala agora ou falou há pouco (o microfone pode ter ouvido)."""
        if self._phase is Phase.SPEAKING or time.monotonic() - self._spoken_at < within_s:
            return " ".join(self._spoken[-4:])
        return ""

    async def answer(self, result: AgentResult) -> bool:
        """Fala a resposta de um turno; interrompida, avisa ``on_cut`` do que faltou."""
        finished = await self.say(result.text)
        if not finished and self.unsaid and self._on_cut is not None:
            self._on_cut(result, self.unsaid)
        return finished

    async def say(self, text: str) -> bool:
        """Fala frase a frase; a próxima é sintetizada enquanto a atual toca."""
        self.unsaid = ""
        parts = sentences(for_speech(text))
        if not parts or self._muted:
            return False
        if not self.recent_speech():
            self._spoken = []
        self.phase = Phase.SPEAKING
        upcoming: asyncio.Task[Audio] | None = asyncio.create_task(self._tts.synthesize(parts[0]))
        try:
            for index in range(len(parts)):
                self.unsaid = " ".join(parts[index:])
                self.speech = " ".join(parts[max(index - 1, 0) : index + 1])
                self._spoken = [*self._spoken, parts[index]][-4:]
                assert upcoming is not None  # noqa: S101 - sempre há uma frase agendada aqui
                audio = await upcoming
                upcoming = None
                if index + 1 < len(parts):
                    upcoming = asyncio.create_task(self._tts.synthesize(parts[index + 1]))
                if self._muted or not await self._player.play(audio.scaled(self._volume)):
                    return False
            self.unsaid = ""
            return True
        finally:
            self.speech = ""
            self._spoken_at = time.monotonic()
            if upcoming is not None:
                upcoming.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await upcoming
            self.phase = Phase.IDLE

    # ------------------------------------------------------------------ avisos

    def notice(self, message: str) -> None:
        """Aviso do agendador: falado agora se ela estiver livre, ou logo depois."""
        line = self.theme.paint(f"aviso ▸ {message}", (255, 210, 63), bold=True)
        self.print(f"\n{line}")
        self._notices.append(message)
        if self.idle:
            self._current = asyncio.create_task(self._flush_notices())

    async def _flush_notices(self) -> None:
        while self._notices:
            message = self._notices.pop(0)
            self._muted = False
            await self.say(message)

    def print(self, text: str) -> None:
        print(text, file=self._out, flush=True)


class VoiceConfirmation:
    """Confirmação por voz ("sim" ou "não"); a física continua sendo no teclado."""

    def __init__(self, keyboard: ConfirmationChannel, attempts: int = 2) -> None:
        self._keyboard = keyboard
        self._attempts = attempts
        self._session: VoiceSession | None = None

    def attach(self, session: VoiceSession) -> None:
        self._session = session

    async def ask(self, prompt: str, kind: DecisionKind) -> bool:
        session = self._session
        if session is None:
            return await self._keyboard.ask(prompt, kind)
        if kind is DecisionKind.CONFIRM_PHYSICAL:
            # Voz pode vir de um vídeo ou de outra pessoa: ação crítica só no teclado.
            await session.say("Essa precisa de confirmação no teclado.")
            return await self._keyboard.ask(prompt, kind)
        session.print(session.theme.paint(f"  ⚠ {prompt} (sim ou não)", (255, 210, 63)))
        try:
            return await self._ask_aloud(session, prompt)
        finally:
            session.phase = Phase.THINKING  # a confirmação acontece no meio do turno

    async def _ask_aloud(self, session: VoiceSession, prompt: str) -> bool:
        question = f"{prompt} Sim ou não?"
        for _ in range(self._attempts):
            if not await session.say(question):
                return False  # interrompida: na dúvida, não
            heard = await session.listen()
            if heard is None:
                break
            session.print(f"{session.theme.user_prompt()}{heard}")
            answer = yes_or_no(heard)
            if answer is not None:
                return answer
            question = "Não entendi. Sim ou não?"
        await session.say("Cancelado.")
        return False


class VoiceNotifier:
    """Lembretes e avisos de prazo falados (e escritos no terminal)."""

    def __init__(self) -> None:
        self._session: VoiceSession | None = None

    def attach(self, session: VoiceSession) -> None:
        self._session = session

    async def notify(self, title: str, message: str) -> None:
        if self._session is not None:
            self._session.notice(message)
