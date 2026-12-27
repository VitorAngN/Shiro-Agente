"""O arquivo aberto no editor, as mudanças propostas e o que nunca é enviado."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePath

MAX_FILE = 400_000
_WINDOW_LINES = 700  # em volta do cursor, num arquivo grande

_SECRET = re.compile(
    r"(?:^|[/\\])(?:\.env(?:\..*)?|id_(?:rsa|ed25519|ecdsa|dsa)|\.npmrc|\.pypirc|\.netrc"
    r"|shiro\.toml|.*credential.*|.*secret.*\.(?:json|ya?ml|toml|txt|ini)"
    r"|.*\.(?:pem|key|pfx|p12|kdbx|keystore|jks|token))$",
    re.IGNORECASE,
)


def is_secret_path(path: str) -> bool:
    """Arquivos de senha e chave: nem o conteúdo nem o nome vão para uma IA."""
    return _SECRET.search(path) is not None


@dataclass(frozen=True)
class Problem:
    line: int  # a partir de 1
    message: str
    error: bool = True


@dataclass(frozen=True)
class EditorState:
    client: str  # janela do editor
    root: str
    path: str
    relative: str
    language: str
    text: str
    line: int
    selection: tuple[int, int] | None = None  # linhas, inclusive
    selected: str = ""
    problems: tuple[Problem, ...] = ()
    focused: bool = True

    @property
    def name(self) -> str:
        return PurePath(self.relative.replace("\\", "/")).name

    def errors(self) -> tuple[Problem, ...]:
        return tuple(p for p in self.problems if p.error)

    def numbered(self, around: int = _WINDOW_LINES) -> str:
        """O arquivo com o número de cada linha; se for grande, só a volta do cursor."""
        lines = self.text.split("\n")
        first = max(0, self.line - 1 - around) if len(lines) > 2 * around else 0
        last = min(len(lines), self.line + around) if len(lines) > 2 * around else len(lines)
        shown = [f"{i}| {line}" for i, line in enumerate(lines[first:last], start=first + 1)]
        if first:
            shown.insert(0, f"(linhas 1 a {first} omitidas)")
        if last < len(lines):
            shown.append(f"(linhas {last + 1} a {len(lines)} omitidas)")
        return "\n".join(shown)


@dataclass(frozen=True)
class Edit:
    old: str
    new: str


@dataclass(frozen=True)
class Note:
    line: int
    text: str


def apply_edits(state: EditorState, edits: tuple[Edit, ...]) -> str | EditError:
    """O arquivo com as trocas feitas. Cada trecho antigo precisa ser achado sem dúvida."""
    text = state.text
    for number, edit in enumerate(edits, start=1):
        if not edit.old:
            if text.strip():
                return EditError(f"a troca {number} não diz qual trecho mudar")
            text = edit.new  # arquivo vazio: é conteúdo novo
            continue
        count = text.count(edit.old)
        if count == 0:
            return EditError(f"o trecho antigo da troca {number} não existe no arquivo")
        at = text.find(edit.old)
        if count > 1:
            near = _inside_selection(state, text, edit.old)
            if near is None:
                return EditError(
                    f"o trecho antigo da troca {number} aparece {count} vezes; inclua mais linhas"
                )
            at = near
        text = text[:at] + edit.new + text[at + len(edit.old) :]
    if text == state.text:
        return EditError("as trocas não mudam nada")
    return text


def _inside_selection(state: EditorState, text: str, old: str) -> int | None:
    """Trecho repetido: vale o que está na seleção, se houver um só lá dentro."""
    if not state.selected or text.count(state.selected) != 1 or state.selected.count(old) != 1:
        return None
    return text.find(state.selected) + state.selected.find(old)


@dataclass(frozen=True)
class EditError:
    reason: str
