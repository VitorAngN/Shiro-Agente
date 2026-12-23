"""Conferência do código que uma IA escreveu para uma ação nova (ADR-0028).

Só passa um subconjunto pequeno do Python: contas, texto, datas e a internet pelo ``http``
que a SHIRO entrega. Arquivos, programas, registro e senhas ficam de fora. É a primeira
barreira; a segunda é o processo separado que bloqueia as mesmas coisas ao rodar.
"""

from __future__ import annotations

import ast

MAX_CODE = 20_000
MIN_TESTS = 2
ALLOWED_IMPORTS = frozenset(
    {
        "base64",
        "calendar",
        "collections",
        "colorsys",
        "csv",
        "datetime",
        "decimal",
        "fractions",
        "hashlib",
        "html",
        "itertools",
        "json",
        "math",
        "random",
        "re",
        "statistics",
        "string",
        "textwrap",
        "time",
        "unicodedata",
        "urllib.parse",
        "zoneinfo",
    }
)
_BANNED_NAMES = frozenset(
    {
        "breakpoint",
        "compile",
        "delattr",
        "eval",
        "exec",
        "getattr",
        "globals",
        "help",
        "input",
        "locals",
        "open",
        "setattr",
        "vars",
    }
)
# Módulos que dá para alcançar por dentro dos permitidos (ex.: ``random`` importa ``os``).
_BANNED_ATTRIBUTES = frozenset(
    {
        "builtins",
        "codecs",
        "ctypes",
        "importlib",
        "io",
        "modules",
        "os",
        "pathlib",
        "popen",
        "shutil",
        "socket",
        "subprocess",
        "sys",
        "system",
        "tempfile",
    }
)


def check_code(code: str, tests: str) -> str | None:
    """O problema do código ou dos testes, ou ``None`` se pode ser testado."""
    problem = _check(code, "código")
    if problem:
        return problem
    problem = _check(tests, "testes")
    if problem:
        return problem
    functions = {n.name: n for n in ast.parse(code).body if isinstance(n, ast.FunctionDef)}
    run = functions.get("run")
    if run is None or [a.arg for a in run.args.args] != ["args", "http"]:
        return "o código precisa definir def run(args, http)"
    count = sum(
        isinstance(n, ast.FunctionDef) and n.name.startswith("test_") for n in ast.parse(tests).body
    )
    if count < MIN_TESTS:
        return f"faltam testes: pelo menos {MIN_TESTS} funções test_"
    return None


def _check(source: str, what: str) -> str | None:
    if len(source) > MAX_CODE:
        return f"{what} grande demais"
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        return f"{what} com erro de sintaxe: {exc}"
    for node in ast.walk(tree):
        problem = _problem(node)
        if problem:
            return f"{what}, linha {getattr(node, 'lineno', '?')}: {problem}"
    return None


def _problem(node: ast.AST) -> str | None:
    if isinstance(node, ast.Import):
        bad = [a.name for a in node.names if a.name not in ALLOWED_IMPORTS]
        return f"import não permitido: {', '.join(bad)}" if bad else None
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        if node.level or module not in ALLOWED_IMPORTS:
            return f"import não permitido: {module or 'relativo'}"
        bad = [a.name for a in node.names if _hidden(a.name) or a.name == "*"]
        return f"import não permitido: {', '.join(bad)}" if bad else None
    if isinstance(node, ast.Attribute) and _hidden(node.attr):
        return f"acesso não permitido: .{node.attr}"
    if isinstance(node, ast.Name) and (node.id in _BANNED_NAMES or node.id.startswith("__")):
        return f"nome não permitido: {node.id}"
    if isinstance(node, ast.AsyncFunctionDef):
        return "use def, não async def"
    return None


def _hidden(name: str) -> bool:
    return name.startswith("_") or name in _BANNED_ATTRIBUTES
