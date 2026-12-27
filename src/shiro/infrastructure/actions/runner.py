"""Processo separado que testa ou roda uma ação aprendida.

Recebe um JSON na entrada e devolve um JSON na saída. Antes de rodar o código, instala um
gancho de auditoria do Python que bloqueia escrever arquivos, ler fora do próprio Python,
abrir programas, mexer no registro e falar com serviços deste PC. O gancho não sai mais.

É um script solto: não importa nada do ``shiro``.
"""

from __future__ import annotations

import builtins
import contextlib
import io
import json
import os
import sys
import traceback
from typing import Any

_BLOCKED = (
    "subprocess.",
    "os.system",
    "os.exec",
    "os.posix_spawn",
    "os.spawn",
    "os.startfile",
    "os.fork",
    "os.kill",
    "os.remove",
    "os.rename",
    "os.rmdir",
    "os.mkdir",
    "os.link",
    "os.symlink",
    "os.truncate",
    "os.chmod",
    "os.chown",
    "os.putenv",
    "os.unsetenv",
    "shutil.",
    "tempfile.",
    "winreg.",
    "_winapi.",
    "ctypes.",
    "msvcrt.",
    "sqlite3.",
    "webbrowser.",
    "ftplib.",
    "smtplib.",
    "socket.bind",
    "sys.addaudithook",
)
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def _install_guard(*, network: bool) -> None:
    # O Python do uv no Windows fica atrás de um atalho de pasta: vale o caminho como o
    # Python o conhece e também o real.
    roots = tuple(
        os.path.normcase(form) + os.sep
        for p in {sys.prefix, sys.base_prefix, sys.exec_prefix}
        for form in {os.path.abspath(p), os.path.realpath(p)}  # noqa: PTH100
    )
    certificates = {
        os.path.normcase(os.path.realpath(os.environ[name]))
        for name in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE")
        if os.environ.get(name)
    }
    # Arquivos do sistema que a rede precisa ler fora do Windows.
    system = ("/etc/ssl/", "/etc/pki/", "/etc/resolv.conf", "/etc/hosts", "/etc/nsswitch.conf")
    zones = ("/usr/share/zoneinfo/",)

    def readable(path: Any) -> bool:
        if isinstance(path, int) or path is None:
            return True
        full = os.path.normcase(os.path.abspath(os.fsdecode(path)))  # noqa: PTH100
        return (
            full.startswith(roots)
            or full + os.sep in roots
            or full in certificates
            or full.startswith(system + zones)
        )

    def hook(event: str, args: tuple[Any, ...]) -> None:
        if event == "open":
            path, mode, flags = args
            writing = bool(set(mode or "") & set("wax+")) or bool((flags or 0) & _WRITE_FLAGS)
            if writing or not readable(path):
                raise PermissionError(f"ação aprendida não pode mexer em arquivos ({path})")
        elif event in ("os.listdir", "os.scandir"):
            if not readable(args[0]):
                raise PermissionError("ação aprendida não pode ver pastas")
        elif event == "socket.connect":
            address = args[1]
            host = str(address[0]) if isinstance(address, tuple) else "local"
            if not network:
                raise PermissionError("os testes não podem usar a internet")
            if host == "local" or host.startswith(("127.", "0.", "::1", "::ffff:127.")):
                raise PermissionError("ação aprendida não pode falar com serviços deste PC")
        elif event.startswith(_BLOCKED):
            raise PermissionError(f"ação aprendida não pode usar {event}")

    sys.addaudithook(hook)


def _namespace(allowed: frozenset[str]) -> dict[str, Any]:
    real_import = builtins.__import__

    def limited_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name not in allowed and name.split(".")[0] not in {a.split(".")[0] for a in allowed}:
            raise ImportError(f"import não permitido: {name}")
        return real_import(name, *args, **kwargs)

    hidden = {"open", "eval", "exec", "compile", "input", "breakpoint", "help", "exit", "quit"}
    safe = {k: v for k, v in vars(builtins).items() if k not in hidden}
    safe["__import__"] = limited_import
    return {"__builtins__": safe, "__name__": "acao"}


def _load(source: str, label: str, space: dict[str, Any]) -> None:
    exec(compile(source, label, "exec"), space)  # noqa: S102 - é o trabalho deste processo


def _reason(exc: BaseException) -> str:
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.filename.startswith("<")]
    where = f" ({frames[-1].filename}, linha {frames[-1].lineno})" if frames else ""
    return f"{type(exc).__name__}: {exc}{where}"[:600]


def _test(job: dict[str, Any], space: dict[str, Any]) -> dict[str, Any]:
    _load(job["code"], "<código>", space)
    _load(job["tests"], "<testes>", space)
    names = [n for n, v in space.items() if n.startswith("test_") and callable(v)]
    for name in names:
        try:
            space[name]()
        except BaseException as exc:
            return {"ok": False, "error": f"{name}: {_reason(exc)}"}
    return {"ok": True, "tests": len(names)}


def _run(job: dict[str, Any], space: dict[str, Any], http: Any) -> dict[str, Any]:
    _load(job["code"], "<código>", space)
    return {"ok": True, "result": str(space["run"](job["args"], http))[:4000]}


def main() -> None:
    sys.dont_write_bytecode = True
    job = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    testing = job["mode"] == "test"
    client: Any = None
    if not testing:
        import httpx

        client = httpx.Client(timeout=10.0, follow_redirects=True, trust_env=job["proxy"])
    allowed = frozenset(job["imports"])
    for module in allowed:  # carregados antes do bloqueio
        __import__(module)
    space = _namespace(allowed)
    _install_guard(network=not testing)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            answer = _test(job, space) if testing else _run(job, space, client)
    except BaseException as exc:
        answer = {"ok": False, "error": _reason(exc)}
    sys.stdout.buffer.write(json.dumps(answer, ensure_ascii=False).encode("utf-8"))
    sys.stdout.buffer.flush()
    os._exit(0)  # nada do código aprendido roda depois da resposta


if __name__ == "__main__":
    main()
