"""Montagem dos modelos: o local (Ollama) e a cadeia da nuvem com limites."""

from __future__ import annotations

from collections.abc import Iterable

from shiro.application.skills.learning import Ask
from shiro.config.settings import Settings
from shiro.domain.models import CompletionRequest, Message, Role
from shiro.domain.ports import LLMProvider
from shiro.infrastructure.llm.gemini import GeminiProvider
from shiro.infrastructure.llm.guard import CloudLimits, FallbackProvider, GuardedProvider
from shiro.infrastructure.llm.ollama import OllamaProvider
from shiro.infrastructure.llm.terminal import (
    ClaudeCodeProvider,
    GrokBuildProvider,
    find_program,
)
from shiro.infrastructure.llm.vision import GeminiVision
from shiro.infrastructure.persistence.usage import SqliteUsageLedger
from shiro.infrastructure.system.secrets import get_api_key
from shiro.infrastructure.tools.web import GuardedSearch


def build_web_searcher(settings: Settings, ledger: SqliteUsageLedger) -> GuardedSearch | None:
    """Pesquisa na web pelo Gemini, nos mesmos limites do Tier 2 (precisa da chave)."""
    cloud = settings.llm.cloud
    key = get_api_key("gemini") if cloud.enabled else None
    if not key:
        return None
    limits = CloudLimits(
        rpm_limit=cloud.rpm_limit,
        daily_request_limit=cloud.daily_request_limit,
        daily_budget_usd=cloud.daily_budget_usd,
        price_input_per_mtok=cloud.price_input_per_mtok,
        price_output_per_mtok=cloud.price_output_per_mtok,
    )
    gemini = GeminiProvider(api_key=key, model=cloud.model)
    return GuardedSearch(gemini, GuardedProvider(gemini, limits=limits, ledger=ledger))


def build_local_llm(settings: Settings) -> OllamaProvider:
    local = settings.llm.local
    return OllamaProvider(
        host=local.base_url,
        model=local.model,
        num_ctx=local.num_ctx,
        num_gpu=local.num_gpu,
        keep_alive=local.keep_alive,
    )


def build_cloud_llm(
    settings: Settings, ledger: SqliteUsageLedger
) -> tuple[LLMProvider | None, str]:
    """Fila do Tier 2 e uma frase de estado para mostrar ao usuário."""
    cloud = settings.llm.cloud
    if not cloud.enabled:
        return None, "nuvem desligada no shiro.toml"
    chain = cloud_chain(settings, ledger, dict.fromkeys((cloud.provider, *cloud.fallback)))
    if not chain:
        return None, "nuvem sem chave: rode 'shiro secrets set gemini'"
    queue = FallbackProvider(chain, timeout_s=settings.agent.step_timeout_s)
    return queue, "nuvem: " + " → ".join(f"{p.name}/{p.model}" for p in chain)


def build_teacher(settings: Settings, ledger: SqliteUsageLedger) -> Ask | None:
    """Quem monta as habilidades novas: a fila de professores, com prazo maior (ADR-0028)."""
    if not settings.llm.cloud.enabled:
        return None
    limit = settings.skills.teacher_timeout_s
    chain = cloud_chain(settings, ledger, dict.fromkeys(settings.skills.teachers), limit)
    if not chain:
        return None
    queue = FallbackProvider(chain, timeout_s=limit)

    async def ask(rules: str, prompt: str) -> tuple[str, str]:
        request = CompletionRequest(
            messages=(
                Message(role=Role.SYSTEM, content=rules),
                Message(role=Role.USER, content=prompt),
            )
        )
        response = await queue.complete(request)
        return response.text, response.provider

    return ask


def cloud_chain(
    settings: Settings,
    ledger: SqliteUsageLedger,
    names: Iterable[str],
    timeout_s: float | None = None,
) -> list[LLMProvider]:
    """Os provedores pedidos que dão para usar: com chave ou com o programa instalado."""
    cloud = settings.llm.cloud
    chain: list[LLMProvider] = []
    for name in names:
        if name == "gemini":
            if key := get_api_key("gemini"):
                gemini = GeminiProvider(api_key=key, model=cloud.model)
                limits = CloudLimits(
                    rpm_limit=cloud.rpm_limit,
                    daily_request_limit=cloud.daily_request_limit,
                    daily_budget_usd=cloud.daily_budget_usd,
                    price_input_per_mtok=cloud.price_input_per_mtok,
                    price_output_per_mtok=cloud.price_output_per_mtok,
                )
                chain.append(GuardedProvider(gemini, limits=limits, ledger=ledger))
            continue
        terminal = cloud.claude_code if name == "claude_code" else cloud.grok_build
        provider_type = ClaudeCodeProvider if name == "claude_code" else GrokBuildProvider
        program = find_program(terminal.command)
        if program is None:
            continue
        provider = provider_type(
            program, model=terminal.model, timeout_s=timeout_s or terminal.timeout_s
        )
        limits = CloudLimits(rpm_limit=20, daily_request_limit=terminal.daily_request_limit)
        chain.append(GuardedProvider(provider, limits=limits, ledger=ledger))
    return chain


def build_vision(settings: Settings, ledger: SqliteUsageLedger) -> GeminiVision | None:
    """Visão da tela pelo Gemini, nos mesmos limites do Tier 2 (precisa da chave)."""
    cloud = settings.llm.cloud
    key = get_api_key("gemini") if cloud.enabled else None
    if not key:
        return None
    limits = CloudLimits(
        rpm_limit=cloud.rpm_limit,
        daily_request_limit=cloud.daily_request_limit,
        daily_budget_usd=cloud.daily_budget_usd,
        price_input_per_mtok=cloud.price_input_per_mtok,
        price_output_per_mtok=cloud.price_output_per_mtok,
    )
    gemini = GeminiProvider(api_key=key, model=cloud.model)
    return GeminiVision(gemini, GuardedProvider(gemini, limits=limits, ledger=ledger))
