"""Ferramentas e frases da equipe de agentes."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field

from shiro.application.team.service import AgentTeam
from shiro.domain.models import RiskLevel, ToolResult
from shiro.domain.ports import Tool, ToolContext, ToolSpec
from shiro.domain.text import normalize

GROUP = "team"
KEYWORDS = ("equipe*", "agentes", "em paralelo", "varias ias")


class _Args(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TeamArgs(_Args):
    request: str = Field(
        min_length=5, max_length=2000, description="O pedido inteiro, com os detalhes ditos"
    )


class NoArgs(_Args):
    pass


class StartTeamTool:
    spec = ToolSpec(
        name="start_team",
        description=(
            "Divide um pedido grande entre vários agentes em paralelo, em segundo plano: "
            "pesquisas na internet e mudanças nos projetos de código do usuário."
        ),
        args_model=TeamArgs,
        risk=RiskLevel.R1,
        external=True,
        group=GROUP,
    )

    def __init__(self, team: AgentTeam) -> None:
        self._team = team

    def describe(self, args: BaseModel) -> str:
        return "dividir o pedido entre os agentes"

    async def run(self, args: BaseModel, ctx: ToolContext) -> ToolResult:
        return self._team.start(TeamArgs.model_validate(args.model_dump()).request)


class TeamStatusTool:
    spec = ToolSpec(
        name="team_status",
        description="Diz em que pé está cada agente da equipe.",
        args_model=NoArgs,
        risk=RiskLevel.R0,
        output_trusted=False,
        group=GROUP,
    )

    def __init__(self, team: AgentTeam) -> None:
        self._team = team

    def describe(self, args: BaseModel) -> str:
        return "ver como está a equipe"

    async def run(self, args: BaseModel, ctx: ToolContext) -> ToolResult:
        return self._team.status()


class StopTeamTool:
    spec = ToolSpec(
        name="stop_team",
        description="Para os agentes da equipe.",
        args_model=NoArgs,
        risk=RiskLevel.R1,
        group=GROUP,
    )

    def __init__(self, team: AgentTeam) -> None:
        self._team = team

    def describe(self, args: BaseModel) -> str:
        return "parar a equipe"

    async def run(self, args: BaseModel, ctx: ToolContext) -> ToolResult:
        return await self._team.stop()


def team_tools(team: AgentTeam) -> list[Tool]:
    return [StartTeamTool(team), TeamStatusTool(team), StopTeamTool(team)]


_CALL = r"^(?:(?:ei|ok|oi|hey)\s+)?(?:shiro\s+)?"
_WHO = r"(?:a\s+|uma\s+|os\s+|sua\s+|seus\s+)?(?:equipe(?:\s+de\s+agentes)?|agentes)"
_START = re.compile(
    _CALL
    + r"(?:(?:monta|monte|chama|chame|cria|crie|coloca|coloque|bota|bote|usa|use|manda|mande)\s+"
    + _WHO
    + r"\s+(?:pra|para|a)\s+.{4,}|(?:divide|divida)\s+.*\bentre\s+"
    + _WHO
    + r"\b.*)$",
    re.DOTALL,
)
_STATUS = re.compile(
    _CALL + r"(?:como\s+(?:esta|ta|vai|anda)|cade)\s+(?:a\s+equipe|os\s+agentes)(?:\s+ai)?$"
)
_STOP = re.compile(_CALL + r"(?:para|pare|cancela|cancele)\s+(?:a\s+equipe|os\s+agentes)$")

type Calls = list[tuple[str, dict[str, object]]]


def team_rule(text: str) -> Calls | None:
    """ "monta uma equipe para X", "como está a equipe", "para a equipe", sem o modelo."""
    command = normalize(text)
    if _STATUS.match(command):
        return [("team_status", {})]
    if _STOP.match(command):
        return [("stop_team", {})]
    if _START.match(command):
        return [("start_team", {"request": " ".join(text.split())[:2000]})]
    return None
