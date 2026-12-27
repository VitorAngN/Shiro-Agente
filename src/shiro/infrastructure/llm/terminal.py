"""IAs de terminal na fila da nuvem: Claude Code e Grok Build (ADR-0028).

Usam o login da própria pessoa no programa, então a cota é a da assinatura e não há
chave de API. Rodam sem ferramentas próprias, numa pasta vazia: só respondem.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from shiro.domain.models import CompletionRequest, CompletionResponse, Usage
from shiro.domain.ports import LLMError, LLMQuotaError
from shiro.infrastructure.llm.protocol import parse_reply, render

# Com estas variáveis o programa cobraria da chave de API em vez de usar a assinatura.
_BILLING_VARS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "XAI_API_KEY",
    "GROK_CODE_XAI_API_KEY",
)
_QUOTA = re.compile(
    r"\b(?:usage|session|weekly|rate|opus|sonnet)[ -]limit|hit your .*limit|limit reached"
    r"|out of (?:credits|usage)|quota|too many requests|\b429\b",
    re.IGNORECASE,
)
_SYSTEM = "Voce e o cerebro da assistente Shiro. Siga as instrucoes e o formato do pedido."


@dataclass(frozen=True)
class Finished:
    code: int
    out: str
    err: str


type Runner = Callable[[Sequence[str], str, Path, float], Awaitable[Finished]]
"""(comando, entrada, pasta, prazo) → resultado."""


def find_program(command: str) -> str | None:
    """Caminho do programa, também na pasta em que o instalador dele costuma pôr."""
    found = shutil.which(command)
    if found:
        return found
    for folder in (Path.home() / ".local" / "bin", Path.home() / ".grok" / "bin"):
        for name in (command, f"{command}.exe"):
            if (folder / name).is_file():
                return str(folder / name)
    return None


def clean_env(env: Mapping[str, str]) -> dict[str, str]:
    return {key: value for key, value in env.items() if key.upper() not in _BILLING_VARS}


async def run_program(command: Sequence[str], text: str, cwd: Path, timeout_s: float) -> Finished:
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=clean_env(os.environ),
            creationflags=flags,
        )
    except OSError as exc:
        msg = f"não consegui abrir {Path(command[0]).name}: {exc}"
        raise LLMError(msg) from exc
    try:
        async with asyncio.timeout(timeout_s):
            out, err = await process.communicate(text.encode("utf-8"))
    except TimeoutError as exc:
        msg = f"{Path(command[0]).name} demorou mais de {timeout_s:.0f} s"
        raise LLMError(msg) from exc
    finally:
        if process.returncode is None:  # prazo estourado ou turno cancelado
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    return Finished(
        process.returncode or 0, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    )


def _failure(name: str, message: str) -> LLMError:
    text = " ".join(message.split())[:300] or "falhou sem dizer o motivo"
    if _QUOTA.search(text):
        return LLMQuotaError(f"{name}: {text}")
    return LLMError(f"{name}: {text}")


def _last_json(text: str) -> dict[str, Any] | None:
    for line in [text, *reversed(text.splitlines())]:
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return cast("dict[str, Any]", value)
    return None


def _tokens(usage: Any, *names: str) -> int:
    if not isinstance(usage, dict):
        return 0
    values = cast("dict[str, Any]", usage)
    return sum(int(values.get(name) or 0) for name in names)


class _TerminalProvider:
    _name = ""

    def __init__(
        self,
        program: str,
        *,
        model: str = "",
        timeout_s: float = 60.0,
        run: Runner = run_program,
    ) -> None:
        self._program = program
        self._model = model
        self._run = run
        self.timeout_s = timeout_s

    @property
    def name(self) -> str:
        return self._name

    @property
    def model(self) -> str:
        return self._model or "padrão"

    async def warm_up(self, request: CompletionRequest) -> None:
        """Nada para carregar: o programa abre a cada pedido."""

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        started = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="shiro-ia-", ignore_cleanup_errors=True) as folder:
            answer, usage = await self._ask(render(request), Path(folder))
        # Sem ferramentas, a resposta é o próprio texto (ex.: a receita de uma habilidade).
        text, calls = parse_reply(answer) if request.tools else (answer.strip(), ())
        return CompletionResponse(
            provider=self.name,
            model=self.model,
            text=text,
            tool_calls=calls,
            usage=usage,
            latency_ms=round((time.perf_counter() - started) * 1000),
        )

    async def _ask(self, prompt: str, folder: Path) -> tuple[str, Usage]:
        raise NotImplementedError


def claude_answer(done: Finished) -> tuple[str, Usage]:
    """Texto e uso de um ``claude -p --output-format json``, ou o erro dele."""
    data = _last_json(done.out)
    if data is None:
        raise _failure("Claude Code", done.err or done.out)
    result = str(data.get("result") or "")
    if data.get("is_error") or done.code != 0:
        status = data.get("api_error_status")
        raise _failure("Claude Code", f"{result} ({status})" if status else result or done.err)
    usage = data.get("usage")
    return result, Usage(
        prompt_tokens=_tokens(
            usage, "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"
        ),
        completion_tokens=_tokens(usage, "output_tokens"),
    )


class ClaudeCodeProvider(_TerminalProvider):
    """``claude -p``: usa os limites da assinatura do Claude."""

    _name = "claude_code"

    async def _ask(self, prompt: str, folder: Path) -> tuple[str, Usage]:
        command = [
            self._program,
            "-p",
            "--output-format",
            "json",
            "--tools",
            "",
            "--safe-mode",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--system-prompt",
            _SYSTEM,
        ]
        if self._model:
            command += ["--model", self._model]
        return claude_answer(await self._run(command, prompt, folder, self.timeout_s))


class GrokBuildProvider(_TerminalProvider):
    """``grok -p``: usa a assinatura do Grok (SuperGrok ou X Premium+)."""

    _name = "grok_build"

    async def _ask(self, prompt: str, folder: Path) -> tuple[str, Usage]:
        # O Grok não lê a entrada padrão: o pedido vai num arquivo da pasta temporária.
        file = folder / "pedido.txt"
        await asyncio.to_thread(file.write_text, prompt, encoding="utf-8")
        command = [
            self._program,
            "--no-auto-update",
            "--prompt-file",
            str(file),
            "--output-format",
            "json",
            "--max-turns",
            "1",
            "--tools",
            "nenhuma",
            "--deny",
            "*",
            "--disable-web-search",
            "--no-subagents",
        ]
        if self._model:
            command += ["--model", self._model]
        done = await self._run(command, "", folder, self.timeout_s)
        data = _last_json(done.out)
        if data is None or data.get("type") == "error" or done.code != 0:
            message = str(data.get("message") or "") if data else ""
            raise _failure("Grok", message or done.err or done.out)
        usage = data.get("usage")
        return str(data.get("text") or ""), Usage(
            prompt_tokens=_tokens(usage, "input_tokens"),
            completion_tokens=_tokens(usage, "output_tokens"),
        )
