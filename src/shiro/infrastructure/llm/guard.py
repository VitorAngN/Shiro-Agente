"""Proteções da nuvem: limite por minuto, teto diário e cadeia de fallback (ADR-0003).

Nada aqui espera: se um limite foi atingido, a chamada falha na hora com
``LLMError`` e o agente volta para o modelo local. Para voz, responder rápido
com o modelo local é melhor do que esperar a janela do limite abrir.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Sequence

from pydantic import BaseModel, ConfigDict, Field

from shiro.domain.models import CompletionRequest, CompletionResponse
from shiro.domain.ports import LLMError, LLMProvider, LLMQuotaError, UsageLedger
from shiro.structures.window import SlidingWindow

log = logging.getLogger(__name__)

_QUOTA_REST_S = 900.0  # sem hora marcada para voltar: tenta de novo em 15 minutos


class CloudLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    rpm_limit: int = Field(default=5, ge=1)
    daily_request_limit: int = Field(default=200, ge=1)
    daily_budget_usd: float = Field(default=0.5, ge=0)
    price_input_per_mtok: float = Field(default=0.0, ge=0)
    price_output_per_mtok: float = Field(default=0.0, ge=0)

    def cost(self, tokens_in: int, tokens_out: int) -> float:
        return (
            tokens_in * self.price_input_per_mtok + tokens_out * self.price_output_per_mtok
        ) / 1_000_000


class GuardedProvider:
    """Envolve um provedor de nuvem com limites e registro de uso."""

    def __init__(
        self,
        inner: LLMProvider,
        *,
        limits: CloudLimits,
        ledger: UsageLedger,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._inner = inner
        self._limits = limits
        self._ledger = ledger
        self._clock = clock
        self._minute = SlidingWindow(60.0)  # requisições do último minuto

    @property
    def name(self) -> str:
        return self._inner.name

    @property
    def model(self) -> str:
        return self._inner.model

    def __getattr__(self, attribute: str) -> float:
        # O prazo próprio do provedor de terminal continua visível para a fila.
        if attribute == "timeout_s":
            return float(getattr(self._inner, "timeout_s"))  # noqa: B009
        raise AttributeError(attribute)

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        await self.reserve()
        response = await self._inner.complete(request)
        await self.record(response.usage.prompt_tokens, response.usage.completion_tokens)
        return response

    async def reserve(self) -> None:
        """Confere limites e conta mais um pedido (também usado pela pesquisa na web)."""
        await self._check()
        self._minute.add(self._clock())

    async def record(self, tokens_in: int, tokens_out: int) -> None:
        await self._ledger.add(
            self.name, self.model, tokens_in, tokens_out, self._limits.cost(tokens_in, tokens_out)
        )

    async def warm_up(self, request: CompletionRequest) -> None:
        await self._inner.warm_up(request)

    async def _check(self) -> None:
        if self._minute.count(self._clock()) >= self._limits.rpm_limit:
            msg = f"{self.name}: limite de {self._limits.rpm_limit} requisições por minuto"
            raise LLMError(msg)
        requests, cost = await self._ledger.today(self.name)
        if requests >= self._limits.daily_request_limit:
            msg = f"{self.name}: limite diário de {self._limits.daily_request_limit} requisições"
            raise LLMError(msg)
        if self._limits.daily_budget_usd and cost >= self._limits.daily_budget_usd:
            msg = f"{self.name}: orçamento diário de US$ {self._limits.daily_budget_usd} atingido"
            raise LLMError(msg)


class FallbackProvider:
    """Tenta cada provedor em ordem até um responder.

    Quem avisa que a cota acabou fica de fora até a hora de tentar de novo, e o pedido
    já vai direto para o próximo (ADR-0028). ``timeout_s`` vale para cada provedor; os de
    terminal têm um prazo próprio, maior.
    """

    def __init__(
        self,
        providers: Sequence[LLMProvider],
        *,
        timeout_s: float = 20.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not providers:
            msg = "a cadeia de fallback precisa de ao menos um provedor"
            raise ValueError(msg)
        self._providers = tuple(providers)
        self._last = self._providers[0]
        self._timeout_s = timeout_s
        self._clock = clock
        self._resting: dict[int, float] = {}  # posição na fila → quando volta

    @property
    def patience_s(self) -> float:
        """Quanto a fila inteira pode levar (o agente não desiste antes disso)."""
        return sum(self._limit(provider) for provider in self._providers)

    def _limit(self, provider: LLMProvider) -> float:
        return float(getattr(provider, "timeout_s", self._timeout_s))

    @property
    def name(self) -> str:
        return self._last.name

    @property
    def model(self) -> str:
        return self._last.model

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        errors: list[str] = []
        for index, provider in enumerate(self._providers):
            if self._resting.get(index, 0.0) > self._clock():
                errors.append(f"{provider.name}: cota esgotada, aguardando")
                continue
            try:
                async with asyncio.timeout(self._limit(provider)):
                    response = await provider.complete(request)
            except TimeoutError:
                log.warning("provedor %s demorou demais", provider.name)
                errors.append(f"{provider.name}: demorou demais")
                continue
            except LLMError as exc:
                if isinstance(exc, LLMQuotaError):
                    rest = exc.resume_in_s if exc.resume_in_s is not None else _QUOTA_REST_S
                    self._resting[index] = self._clock() + rest
                log.warning("provedor %s falhou: %s", provider.name, exc)
                errors.append(str(exc))
                continue
            self._last = provider
            return response
        raise LLMError("; ".join(errors))

    async def warm_up(self, request: CompletionRequest) -> None:
        await self._providers[0].warm_up(request)
