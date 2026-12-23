"""Conversa em texto com IAs de terminal: o pedido vira um texto só e a resposta volta em JSON.

Os programas de terminal (Claude Code, Grok Build) não recebem as ferramentas da SHIRO
pela API. Aqui elas vão descritas no texto, e a IA responde com ``text`` e ``tool_calls``.
Quem executa continua sendo o agente, com a política e a confirmação de sempre.
"""

from __future__ import annotations

import json
from typing import Any, cast

from shiro.domain.models import CompletionRequest, Message, Role, ToolCall
from shiro.domain.ports import LLMError

_FORMAT = (
    "Responda SOMENTE com um objeto JSON, sem texto em volta e sem bloco de código:\n"
    '{"text": "o que dizer ao usuário", "tool_calls": [{"name": "ferramenta", '
    '"arguments": {}}]}\n'
    "Para agir, preencha tool_calls (text pode ficar vazio) e espere o resultado. "
    "Para só responder, deixe tool_calls vazio. Nunca diga que fez algo sem o resultado."
)


def render(request: CompletionRequest) -> str:
    """O pedido inteiro como texto: instruções, ferramentas, conversa e formato."""
    system = "\n\n".join(m.content for m in request.messages if m.role is Role.SYSTEM)
    sections = [system] if system else []
    if request.tools:
        lines = [
            json.dumps(
                {"name": t.name, "description": t.description, "parameters": t.parameters},
                ensure_ascii=False,
            )
            for t in request.tools
        ]
        sections.append("FERRAMENTAS (uma por linha):\n" + "\n".join(lines))
    talk = [_line(m) for m in request.messages if m.role is not Role.SYSTEM]
    sections.append("CONVERSA:\n" + "\n".join(talk))
    if request.tools:
        sections.append(_FORMAT)
    return "\n\n".join(sections)


def _line(message: Message) -> str:
    if message.role is Role.USER:
        return f"[usuário] {message.content}"
    if message.role is Role.TOOL:
        # Em JSON: um texto da tela não consegue imitar outra linha da conversa.
        content = json.dumps(message.content, ensure_ascii=False)
        return f"[resultado de {message.tool_name or 'ferramenta'}] {content}"
    calls = [{"name": c.name, "arguments": c.arguments} for c in message.tool_calls]
    extra = f" tool_calls={json.dumps(calls, ensure_ascii=False)}" if calls else ""
    return f"[você] {message.content}{extra}"


def find_json(text: str) -> dict[str, Any] | None:
    """O primeiro objeto JSON do texto, mesmo com ``` ou palavras em volta."""
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            start = text.find("{", start + 1)
            continue
        if isinstance(value, dict):
            return cast("dict[str, Any]", value)
        start = text.find("{", start + 1)
    return None


def parse_reply(raw: str) -> tuple[str, tuple[ToolCall, ...]]:
    """(texto, chamadas). Resposta fora do formato vale como texto simples."""
    data = find_json(raw)
    if data is None or not ({"text", "tool_calls"} & data.keys()):
        text = raw.strip()
        if not text:
            msg = "a IA não devolveu resposta"
            raise LLMError(msg)
        return text, ()
    calls: list[ToolCall] = []
    listed: Any = data.get("tool_calls") or []
    for item in cast("list[Any]", listed if isinstance(listed, list) else []):
        if not isinstance(item, dict):
            continue
        entry = cast("dict[str, Any]", item)
        arguments: Any = entry.get("arguments") or {}
        if isinstance(entry.get("name"), str) and isinstance(arguments, dict):
            calls.append(
                ToolCall(
                    id=f"call_{len(calls)}",
                    name=entry["name"],
                    arguments=cast("dict[str, Any]", arguments),
                )
            )
    return str(data.get("text") or "").strip(), tuple(calls)
