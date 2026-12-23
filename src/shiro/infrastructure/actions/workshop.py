"""Oficina das ações aprendidas: guarda, testa, ativa e desfaz (ADR-0028).

Cada ação são três arquivos em ``<dados>/acoes`` (código, testes e ficha), fora do
repositório do projeto. Se o git estiver instalado, cada mudança vira um commit local, para
a pessoa revisar depois. Código mudado à mão só volta a valer se passar de novo nos testes.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model

from shiro.application.skills.learning import NewAction
from shiro.domain.models import RiskLevel, ToolResult
from shiro.domain.ports import Tool, ToolContext, ToolSpec
from shiro.domain.skills.code_check import ALLOWED_IMPORTS, check_code
from shiro.domain.skills.models import ACTIVE, WAITING

log = logging.getLogger(__name__)

RUNNER = Path(__file__).with_name("runner.py")
GROUP = "acoes"
PREFIX = "acao_"
_TIMEOUT_S = 30.0
_TYPES: dict[str, type] = {"string": str, "number": float, "integer": int, "boolean": bool}
_ENV = ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "LANG", "SSL_CERT_FILE", "TZ")
_PROXY = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy")


async def run_isolated(job: dict[str, Any], timeout_s: float = _TIMEOUT_S) -> dict[str, Any]:
    """Roda o ``runner`` com o mínimo do ambiente (sem chaves) e um prazo."""
    env = {k: v for k in (*_ENV, *_PROXY) if (v := os.environ.get(k))}
    job = {**job, "imports": sorted(ALLOWED_IMPORTS), "proxy": any(k in env for k in _PROXY)}
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-B",
        str(RUNNER),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=env,
        creationflags=0x08000000 if sys.platform == "win32" else 0,  # sem janela
    )
    try:
        async with asyncio.timeout(timeout_s):
            out, _ = await process.communicate(json.dumps(job, ensure_ascii=False).encode("utf-8"))
    except TimeoutError:
        return {"ok": False, "error": f"demorou mais de {timeout_s:.0f} s"}
    finally:
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    try:
        answer = json.loads(out.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {"ok": False, "error": "o processo da ação caiu"}
    return answer if isinstance(answer, dict) else {"ok": False, "error": "resposta inválida"}


def _digest(code: str, tests: str) -> str:
    return hashlib.sha256(f"{code}\0{tests}".encode()).hexdigest()


class _Card(BaseModel):
    """Ficha de uma ação, ao lado do código."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    action: NewAction
    status: str = WAITING
    source: str = ""
    digest: str = ""
    keywords: tuple[str, ...] = ()


class LearnedActionTool:
    def __init__(self, action: NewAction) -> None:
        self._action = action
        fields: dict[str, Any] = {
            p.name: (_TYPES[p.type], Field(description=p.description)) for p in action.params
        }
        model = create_model(
            f"Args_{action.name}", __config__=ConfigDict(frozen=True, extra="forbid"), **fields
        )
        self._spec = ToolSpec(
            name=PREFIX + action.name,
            description=f"{action.description} (ação aprendida)",
            args_model=model,
            risk=RiskLevel.R1,
            timeout_s=_TIMEOUT_S + 5,
            output_trusted=False,  # pode trazer texto da internet
            external=True,
            group=GROUP,
        )

    @property
    def spec(self) -> ToolSpec:
        return self._spec

    def describe(self, args: BaseModel) -> str:
        values = ", ".join(str(v) for v in args.model_dump().values())
        return self._action.description.rstrip(".").lower() + (f": {values}" if values else "")

    async def run(self, args: BaseModel, ctx: ToolContext) -> ToolResult:
        answer = await run_isolated(
            {"mode": "run", "code": self._action.code, "args": args.model_dump()}
        )
        if not answer.get("ok"):
            return ToolResult.failure(f"A ação falhou: {answer.get('error', 'sem motivo')}")
        text = str(answer.get("result") or "Feito.")
        return ToolResult.success(text, say=text)


type Register = Callable[[Tool, tuple[str, ...]], None]


class Workshop:
    """Implementa a porta ``ActionWorkshop`` do aprendizado."""

    def __init__(self, folder: Path, register: Register, unregister: Callable[[str], None]) -> None:
        self._folder = folder
        self._register = register
        self._unregister = unregister
        self._active: set[str] = set()

    async def load(self) -> list[str]:
        """Ativa as ações guardadas; devolve os problemas."""
        problems: list[str] = []
        for file in sorted(self._folder.glob("*.json")):
            card = await asyncio.to_thread(self._read, file.stem)
            if isinstance(card, str):
                problems.append(f"ação {file.stem}: {card}")
                continue
            if card.status != ACTIVE:
                continue
            action = card.action
            if card.digest != _digest(action.code, action.tests):
                if problem := await self.verify(action):
                    problems.append(f"ação {action.name} desligada, o código mudou: {problem}")
                    continue
                await self._save(card, f"{action.name}: mudança manual testada")
            self._turn_on(card)
        return problems

    def _read(self, name: str) -> _Card | str:
        try:
            card = json.loads((self._folder / f"{name}.json").read_text(encoding="utf-8"))
            card["action"]["code"] = (self._folder / f"{name}.py").read_text(encoding="utf-8")
            card["action"]["tests"] = (self._folder / f"{name}_testes.py").read_text(
                encoding="utf-8"
            )
            return _Card.model_validate(card)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return f"ficha inválida ({type(exc).__name__})"

    async def verify(self, action: NewAction) -> str | None:
        """O que está errado com a ação, ou ``None`` se o código é aceito e os testes passam."""
        if problem := check_code(action.code, action.tests):
            return problem
        try:
            LearnedActionTool(action)
        except (ValidationError, ValueError, TypeError, NameError) as exc:
            return f"argumentos inválidos: {exc}"
        answer = await run_isolated({"mode": "test", "code": action.code, "tests": action.tests})
        return None if answer.get("ok") else f"teste falhou: {answer.get('error', 'sem motivo')}"

    def free_name(self, wanted: str) -> str:
        base = re.sub(r"[^a-z0-9_]+", "_", wanted.casefold()).strip("_")[:40] or "nova"
        if not base[0].isalpha():
            base = f"a_{base}"
        name, number = base, 2
        while (self._folder / f"{name}.json").exists():
            name, number = f"{base}_{number}", number + 1
        return name

    async def add(
        self, action: NewAction, *, active: bool, source: str, keywords: tuple[str, ...]
    ) -> str:
        """Guarda a ação já verificada; devolve o nome da ferramenta."""
        card = _Card(
            action=action,
            status=ACTIVE if active else WAITING,
            source=source,
            keywords=keywords,
        )
        await self._save(card, f"{action.name}: ação nova ({source})")
        if active:
            self._turn_on(card)
        return PREFIX + action.name

    async def activate(self, tool: str) -> str | None:
        """Liga uma ação que esperava aprovação. Testa de novo: o arquivo pode ter mudado."""
        name = tool.removeprefix(PREFIX)
        if name in self._active:
            return None
        card = await asyncio.to_thread(self._read, name)
        if isinstance(card, str):
            return card
        if problem := await self.verify(card.action):
            return problem
        card = card.model_copy(update={"status": ACTIVE})
        await self._save(card, f"{name}: ativada")
        self._turn_on(card)
        return None

    async def discard(self, tool: str) -> None:
        name = tool.removeprefix(PREFIX)
        self._active.discard(name)
        self._unregister(tool)

        def erase() -> None:
            for suffix in (".json", ".py", "_testes.py"):
                (self._folder / f"{name}{suffix}").unlink(missing_ok=True)

        await asyncio.to_thread(erase)
        await self._commit(f"{name}: esquecida")

    def _turn_on(self, card: _Card) -> None:
        self._active.add(card.action.name)
        self._register(LearnedActionTool(card.action), card.keywords)

    async def _save(self, card: _Card, message: str) -> None:
        action = card.action

        def write() -> None:
            self._folder.mkdir(parents=True, exist_ok=True)
            (self._folder / f"{action.name}.py").write_text(
                action.code, encoding="utf-8", newline="\n"
            )
            (self._folder / f"{action.name}_testes.py").write_text(
                action.tests, encoding="utf-8", newline="\n"
            )
            data = card.model_dump(mode="json")
            data["digest"] = _digest(action.code, action.tests)
            del data["action"]["code"], data["action"]["tests"]
            text = json.dumps(data, ensure_ascii=False, indent=2)
            (self._folder / f"{action.name}.json").write_text(text + "\n", encoding="utf-8")

        await asyncio.to_thread(write)
        await self._commit(message)

    async def _commit(self, message: str) -> None:
        """Histórico local para revisar depois. Sem git, segue sem histórico."""
        git = shutil.which("git")
        if git is None:
            return
        who = ("-c", "user.name=Shiro", "-c", "user.email=shiro@localhost")
        steps: list[tuple[str, ...]] = [
            ("add", "-A"),
            (*who, "-c", "commit.gpgsign=false", "commit", "-q", "-m", message),
        ]
        if not (self._folder / ".git").exists():
            steps.insert(0, ("init", "-q"))
        for step in steps:
            process = await asyncio.create_subprocess_exec(
                git,
                *step,
                cwd=self._folder,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                creationflags=0x08000000 if sys.platform == "win32" else 0,
            )
            if await process.wait() != 0:
                log.info("histórico das ações: git %s não rodou", step[0])
                return
