"""As IAs do modo programação: a fila de sempre e, para o projeto inteiro, o Claude Code.

Para olhar o projeto, o Claude Code roda na pasta dele só com ferramentas de leitura, preso
à pasta e sem acesso aos arquivos de senha e chave.
"""

from __future__ import annotations

import logging
from pathlib import Path

from shiro.domain.models import CompletionRequest, Message, Role
from shiro.domain.ports import LLMError, LLMProvider
from shiro.infrastructure.llm.terminal import Runner, claude_answer, run_program
from shiro.infrastructure.team.workers import claude_command

log = logging.getLogger(__name__)

_NEVER = ",".join(
    f"Read(**/{pattern})"
    for pattern in (".env", ".env.*", "*.pem", "*.key", "*.token", "*credential*", "shiro.toml")
)


class EditorBrain:
    def __init__(
        self,
        good: LLMProvider,
        fast: LLMProvider,
        *,
        program: str | None = None,
        model: str = "",
        project_timeout_s: float = 200.0,
        run: Runner = run_program,
    ) -> None:
        self._good = good
        self._fast = fast
        self._program = program
        self._model = model
        self._timeout_s = project_timeout_s
        self._run = run

    async def answer(self, rules: str, prompt: str, root: str | None) -> str:
        if root and self._program is not None and Path(root).is_dir():  # noqa: ASYNC240
            extra = "\n\nVocê pode ler os outros arquivos do projeto antes de responder."
            command = claude_command(
                self._program,
                self._model,
                "Read,Glob,Grep",
                "Siga o formato pedido.",
                "--disallowedTools",
                _NEVER,
            )
            try:
                done = await self._run(
                    command, f"{rules}{extra}\n\n{prompt}", Path(root), self._timeout_s
                )
                return claude_answer(done)[0]
            except LLMError as exc:
                log.warning("programação: sem olhar o projeto: %s", exc)
        return await _complete(self._good, rules, prompt)

    async def quick(self, rules: str, prompt: str) -> str:
        return await _complete(self._fast, rules, prompt)


async def _complete(provider: LLMProvider, rules: str, prompt: str) -> str:
    request = CompletionRequest(
        messages=(
            Message(role=Role.SYSTEM, content=rules),
            Message(role=Role.USER, content=prompt),
        )
    )
    return (await provider.complete(request)).text
