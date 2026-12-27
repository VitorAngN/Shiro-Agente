"""Ferramentas e frases do modo programação."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field

from shiro.application.editor.coder import CodeAssistant
from shiro.application.editor.companion import Companion
from shiro.application.editor.session import EditorSession
from shiro.domain.models import RiskLevel, ToolResult
from shiro.domain.ports import Tool, ToolContext, ToolSpec
from shiro.domain.text import normalize

GROUP = "editor"
KEYWORDS = (
    "codigo*",
    "funcao",
    "funcoes",
    "classe",
    "metodo",
    "variavel",
    "refator*",
    "bug*",
    "vs code",
    "visual studio code",
    "programa comigo",
)


class _Args(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CodeArgs(_Args):
    request: str = Field(min_length=2, max_length=2000, description="O pedido, como foi dito")
    casual: bool = Field(default=False, description="Frase da conversa aberta; deixe falso")
    project: bool = Field(
        default=False, description="Precisa olhar outros arquivos do projeto (mais lento)"
    )


class ChangeArgs(_Args):
    action: str = Field(
        pattern="^(accept|reject|undo|clear)$", description="accept, reject, undo ou clear (marcas)"
    )


class ModeArgs(_Args):
    talking: bool | None = Field(default=None, description="Tudo que ele fala é sobre o código")
    errors: bool | None = Field(default=None, description="Avisar em voz alta de erro novo")
    comments: bool | None = Field(default=None, description="Comentar o código nas pausas")


class NoArgs(_Args):
    pass


class AskCodeTool:
    spec = ToolSpec(
        name="ask_code",
        description=(
            "Fala do código aberto no VS Code do usuário: explica, opina, acha erros, marca linhas "
            "ou propõe uma mudança que ele aceita ou rejeita. Use para qualquer pedido sobre o "
            "código dele."
        ),
        args_model=CodeArgs,
        risk=RiskLevel.R1,
        timeout_s=240.0,
        output_trusted=False,
        external=True,
        final=True,
        group=GROUP,
    )

    def __init__(self, coder: CodeAssistant) -> None:
        self._coder = coder

    def describe(self, args: BaseModel) -> str:
        return "olhar o código"

    async def run(self, args: BaseModel, ctx: ToolContext) -> ToolResult:
        parsed = CodeArgs.model_validate(args.model_dump())
        return await self._coder.ask(parsed.request, project=parsed.project, casual=parsed.casual)


_SAID = {
    ("accept", "accepted"): "Pronto, apliquei.",
    ("reject", "rejected"): "Tudo bem, deixei como estava.",
    ("undo", "undone"): "Desfeito.",
}
_FAILED = {
    "none": "Não tem nenhuma mudança esperando.",
    "changed": "O arquivo mudou desde que eu propus. Pede de novo que eu refaço.",
    "silence": "O VS Code não respondeu.",
}


class ChangeTool:
    spec = ToolSpec(
        name="code_change",
        description="Aceita, rejeita ou desfaz a mudança proposta no código, ou limpa as marcas.",
        args_model=ChangeArgs,
        risk=RiskLevel.R1,
        group=GROUP,
    )

    def __init__(self, session: EditorSession) -> None:
        self._session = session

    def describe(self, args: BaseModel) -> str:
        action = ChangeArgs.model_validate(args.model_dump()).action
        return {
            "accept": "aplicar a mudança",
            "reject": "descartar a mudança",
            "clear": "limpar as marcas",
        }.get(action, "desfazer a mudança")

    async def run(self, args: BaseModel, ctx: ToolContext) -> ToolResult:
        action = ChangeArgs.model_validate(args.model_dump()).action
        if action == "clear":
            state = self._session.current()
            if state is None:
                return ToolResult.failure("Não estou vendo o VS Code.")
            self._session.clear_notes(state.client)
            return ToolResult.success("Limpei as marcas.", say="Limpei as marcas.")
        if action == "undo":
            result = await self._session.undo()
        else:
            result = await self._session.decide(action == "accept")
        said = _SAID.get((action, result))
        if said is None:
            return ToolResult.failure(_FAILED.get(result, "Não consegui fazer isso no VS Code."))
        return ToolResult.success(said, say=said)


class ModeTool:
    spec = ToolSpec(
        name="code_mode",
        description="Liga ou desliga o modo programação, os avisos de erro e os comentários.",
        args_model=ModeArgs,
        risk=RiskLevel.R1,
        group=GROUP,
    )

    def __init__(self, session: EditorSession, companion: Companion) -> None:
        self._session = session
        self._companion = companion

    def describe(self, args: BaseModel) -> str:
        return "mudar o modo programação"

    async def run(self, args: BaseModel, ctx: ToolContext) -> ToolResult:
        parsed = ModeArgs.model_validate(args.model_dump())
        if parsed.talking is not None:
            self._companion.talking = parsed.talking
        self._companion.switch(errors=parsed.errors, comments=parsed.comments)
        on = [parsed.talking, parsed.errors, parsed.comments]
        if True not in on:
            said = "Certo, fico quieta e só respondo quando você chamar."
        elif parsed.comments:
            said = (
                "Combinado, programo com você: aviso dos erros e comento nas pausas. "
                "Pode falar direto, sem me chamar."
            )
        elif parsed.talking:
            said = "Modo programação ligado. Pode falar direto, sem me chamar, que eu fico ouvindo."
        else:
            said = "Certo, te aviso quando aparecer um erro."
        if True in on and self._session.current() is None:
            said += " Mas ainda não estou vendo o VS Code."
        return ToolResult.success(said, say=said)


class ProblemsTool:
    spec = ToolSpec(
        name="code_problems",
        description="Diz os erros que o VS Code mostra no arquivo aberto.",
        args_model=NoArgs,
        risk=RiskLevel.R0,
        output_trusted=False,
        group=GROUP,
    )

    def __init__(self, session: EditorSession) -> None:
        self._session = session

    def describe(self, args: BaseModel) -> str:
        return "ver os erros do arquivo"

    async def run(self, args: BaseModel, ctx: ToolContext) -> ToolResult:
        state = self._session.current()
        if state is None:
            return ToolResult.failure("Não estou vendo o VS Code.")
        errors = state.errors()
        if not errors:
            said = f"O editor não acusa nenhum erro no {state.name}."
            return ToolResult.success(said, say=said)
        many = "um erro" if len(errors) == 1 else f"{len(errors)} erros"
        listed = ". ".join(f"Linha {p.line}: {p.message[:150]}" for p in errors[:3])
        said = f"O {state.name} tem {many}. {listed}."
        return ToolResult.success(said, say=said)


def editor_tools(session: EditorSession, coder: CodeAssistant, companion: Companion) -> list[Tool]:
    return [
        AskCodeTool(coder),
        ChangeTool(session),
        ModeTool(session, companion),
        ProblemsTool(session),
    ]


# --- Tier 0 --------------------------------------------------------------------

type Calls = list[tuple[str, dict[str, object]]]

_CALL = re.compile(r"^(?:(?:ei|ok|oi|hey)\s+)?(?:shiro\s+)?")
_POLITE = re.compile(r"\s+(?:por favor|ai|entao)$")
_ACCEPT = re.compile(
    r"^(?:(?:pode\s+)?(?:aceita|aceito|aceitar|aplica|aplicar|aceite)(?:\s+(?:isso|a\s+mudanca|essa"
    r"(?:\s+mudanca)?|tudo))?|pode\s+(?:ser|por|botar|colocar)|gostei(?:\s+pode\s+aplicar)?)$"
)
_REJECT = re.compile(
    r"^(?:(?:pode\s+)?(?:rejeita|rejeito|rejeitar|recusa|recusar|descarta|descartar|cancela)"
    r"(?:\s+(?:isso|a\s+mudanca|essa(?:\s+mudanca)?))?|nao\s+(?:quero|gostei|aceita|aplica)"
    r"|deixa\s+(?:como\s+(?:esta|estava|tava)|quieto))$"
)
_UNDO = re.compile(
    r"^(?:desfaz|desfaca|desfazer|volta)\s+(?:isso|a\s+(?:mudanca|ultima\s+mudanca))$"
)

_CLEAR = re.compile(
    r"^(?:limpa|limpe|tira|apaga|remove)\s+(?:as\s+|suas\s+)*(?:marcas|marcacoes|notas)"
    r"(?:\s+(?:do|no)\s+(?:codigo|arquivo|editor))?$"
)

_TALK_ON = re.compile(
    r"^(?:(?:liga|ativa|entra\s+no|inicia|comeca\s+o)\s+(?:o\s+)?)?modo\s+(?:de\s+)?programacao$"
)
_TOGETHER = re.compile(
    r"^(?:me\s+acompanha|acompanha\s+(?:o\s+)?(?:meu\s+)?codigo|programa\s+comigo"
    r"|vamos\s+programar(?:\s+juntos)?|fica\s+de\s+olho\s+no\s+(?:meu\s+)?codigo"
    r"|comenta\s+(?:o\s+)?(?:meu\s+)?codigo\s+enquanto\s+eu\s+(?:programo|escrevo|digito))$"
)
_ERRORS_ON = re.compile(
    r"^me\s+avisa\s+(?:(?:d?os|de|quando\s+(?:der|tiver|aparecer))\s+)(?:um\s+|algum\s+)?erros?$"
)
_OFF = re.compile(
    r"^(?:(?:sai\s+do|desliga\s+o|para\s+o|encerra\s+o)\s+modo\s+(?:de\s+)?programacao"
    r"|para\s+de\s+(?:me\s+)?(?:acompanhar|comentar|avisar)(?:\s+.*)?|fica\s+quieta)$"
)
_PROBLEMS = re.compile(
    r"^(?:quais\s+(?:sao\s+)?os\s+erros|mostra\s+os\s+erros|tem\s+(?:algum\s+)?erro"
    r"\s+n(?:o|esse|este)\s+(?:codigo|arquivo)|quantos\s+erros\s+tem)(?:\s+.*)?$"
)

_VERB = (
    r"(?:explica|explique|refatora|refatore|otimiza|simplifica|corrige|corrija|conserta|arruma"
    r"|troca|troque|substitui|renomeia|comenta|documenta|tipa|melhora|revisa|revise|analisa"
    r"|adiciona|adicione|acrescenta|cria|crie|escreve|escreva|implementa|remove|tira|completa"
    r"|termina|separa|extrai|transforma|converte|muda|mude|coloca|poe|bota|testa|organiza)"
)
_THING = (
    r"\b(?:isso|isto|aqui|essa|esse|esta|este|desse|dessa|nesse|nessa|funcao|funcoes|classe|metodo"
    r"|codigo|linha|linhas|variavel|parametro|argumento|loop|laco|for|while|if|else|switch|try|erro"
    r"|bug|import|teste|testes|trecho|retorno|return|comentario|docstring|tipo|tipos|constante"
    r"|lista|array|dicionario|objeto|query|componente|rota|endpoint)\b"
)
_ABOUT = re.compile(
    r"^(?:(?:me|pode|voce|vc|consegue|quero\s+que\s+voce|da\s+pra)\s+)*"
    + _VERB
    + r"\w*\b.*"
    + _THING
)
_OPINION = re.compile(
    r"^(?:o\s+que\s+(?:voce|vc|c)\s+acha(?:\s+d(?:isso|esse|essa|o|a)\b.*)?|qual\s+(?:e\s+)?(?:a\s+)?sua"
    r"\s+opiniao.*|(?:ta|esta)\s+(?:bom|certo|correto)\s+(?:isso|assim|esse|essa)\b.*"
    r"|isso\s+(?:ta|esta)\s+(?:bom|certo|correto|errado).*|o\s+que\s+(?:essa|esse|isso|esta|este)\b.*"
    r"\b(?:faz|significa|quer\s+dizer)|como\s+(?:eu\s+)?(?:melhoro|arrumo|resolvo|corrijo)\s+.*"
    r"|(?:tem|ve\s+se\s+tem|procura)\s+(?:algum\s+|alguma\s+)?(?:bug|problema|falha|coisa\s+errada).*"
    r"|(?:por\s*que|pq|porque)\s+(?:isso|esse|essa|ta|esta|da|deu)\b.*|qual\s+(?:e\s+)?o\s+(?:erro|problema)"
    r"\b.*|onde\s+(?:ta|esta)\s+o\s+(?:erro|problema|bug)\b.*)$"
)
_PROJECT = re.compile(
    r"\b(?:projeto|outros?\s+arquivos?|resto\s+do\s+codigo|onde\s+(?:e|eh|essa|esse)\s+.*usad"
    r"|quem\s+(?:chama|usa)|arquitetura)\b"
)
# No modo programação, estes pedidos continuam sendo do resto do PC.
_ELSEWHERE = re.compile(
    r"^(?:abre|abra|fecha|feche|pesquisa|pesquise|procura\s+na\s+internet|busca\s+na|toca|toque|pausa"
    r"|lembra|me\s+lembra|anota|aprende|clica|clique|liga|desliga|manda|envia|que\s+horas|que\s+dia"
    r"|guarda|monta\s+uma\s+equipe|como\s+esta\s+(?:a\s+equipe|o\s+tempo)|le\b|leia|traduz|para\b|pare\b"
    r"|obrigad|valeu|tchau|oi$|bom\s+dia|boa\s+(?:tarde|noite))"
)


def _command(text: str) -> str:
    return _POLITE.sub("", _CALL.sub("", normalize(text))).strip()


class ChangeRules:
    """ "aceita", "rejeita", "desfaz isso": só com uma mudança na tela. Olhada antes das outras."""

    def __init__(self, session: EditorSession) -> None:
        self._session = session

    def __call__(self, text: str) -> Calls | None:
        command = _command(text)
        if self._session.proposal is not None:
            if _ACCEPT.match(command):
                return [("code_change", {"action": "accept"})]
            if _REJECT.match(command):
                return [("code_change", {"action": "reject"})]
        if self._session.accepted is not None and _UNDO.match(command):
            return [("code_change", {"action": "undo"})]
        if self._session.current() is not None and _CLEAR.match(command):
            return [("code_change", {"action": "clear"})]
        return mode_rule(command)


def mode_rule(command: str) -> Calls | None:
    if _TOGETHER.match(command):
        return [("code_mode", {"talking": True, "errors": True, "comments": True})]
    if _TALK_ON.match(command):
        return [("code_mode", {"talking": True})]
    if _ERRORS_ON.match(command):
        return [("code_mode", {"errors": True})]
    if _OFF.match(command):
        return [("code_mode", {"talking": False, "errors": False, "comments": False})]
    return None


class CodeRules:
    """Pedido sobre o código, com o VS Code em uso. Olhada depois de todas as outras."""

    def __init__(self, session: EditorSession, companion: Companion) -> None:
        self._session = session
        self._companion = companion

    def __call__(self, text: str) -> Calls | None:
        if not self._session.in_use():
            return None
        command = _command(text)
        if _PROBLEMS.match(command):
            return [("code_problems", {})]
        about = _ABOUT.match(command) or _OPINION.match(command)
        talking = self._companion.talking and not _ELSEWHERE.match(command)
        if not about and not (talking and len(command.split()) >= 2):
            return None
        args: dict[str, object] = {"request": " ".join(text.split())[:2000]}
        if _PROJECT.search(command):
            args["project"] = True
        if self._companion.talking:
            args["casual"] = True
        return [("ask_code", args)]
