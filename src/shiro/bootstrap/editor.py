"""Montagem do modo programação (ADR-0030)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from shiro.application.editor.coder import CodeAssistant, CodeBrain
from shiro.application.editor.companion import Companion
from shiro.application.editor.session import EditorSession
from shiro.bootstrap.llm import cloud_chain
from shiro.config.settings import Settings
from shiro.infrastructure.editor.brain import EditorBrain
from shiro.infrastructure.llm.guard import FallbackProvider
from shiro.infrastructure.llm.terminal import find_program
from shiro.infrastructure.persistence.usage import SqliteUsageLedger


@dataclass
class Editor:
    session: EditorSession
    coder: CodeAssistant
    companion: Companion


def build_brain(settings: Settings, ledger: SqliteUsageLedger) -> CodeBrain | None:
    editor = settings.editor
    if not settings.llm.cloud.enabled:
        return None
    good = cloud_chain(settings, ledger, dict.fromkeys(editor.brains), editor.timeout_s)
    if not good:
        return None
    # Comentar em tempo real gasta muitos pedidos: usa só a primeira IA rápida disponível.
    fast = cloud_chain(settings, ledger, dict.fromkeys(editor.fast_brains), 30.0)[:1] or good[:1]
    claude = settings.llm.cloud.claude_code
    return EditorBrain(
        FallbackProvider(good, timeout_s=editor.timeout_s),
        FallbackProvider(fast, timeout_s=30.0),
        program=find_program(claude.command),
        model=claude.model,
    )


def build_editor(
    settings: Settings,
    ledger: SqliteUsageLedger,
    say: Callable[[str], Awaitable[None]],
    brain: CodeBrain | None = None,
) -> Editor | None:
    editor = settings.editor
    if not editor.enabled:
        return None
    brain = brain or build_brain(settings, ledger)
    if brain is None:
        return None
    session = EditorSession()
    coder = CodeAssistant(session, brain)
    companion = Companion(
        session,
        coder,
        say,
        error_after_s=editor.error_after_s,
        comment_after_s=editor.comment_after_s,
        comment_every_s=editor.comment_every_s,
    )
    return Editor(session, coder, companion)
