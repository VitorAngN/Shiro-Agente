"""Ações aprendidas: o que o código não pode fazer, os testes e o ciclo de vida."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from shiro.application.skills.learning import ActionParam, NewAction
from shiro.domain.ports import Tool, ToolContext
from shiro.domain.skills.code_check import check_code
from shiro.infrastructure.actions.workshop import RUNNER, Workshop, run_isolated
from shiro.infrastructure.llm.terminal import run_program
from tests.fakes.agent import FixedClock

CODE = "def run(args, http):\n    return f\"São {args['reais'] / 5} dólares.\"\n"
TESTS = (
    "def test_dez():\n    assert run({'reais': 10}, None) == 'São 2.0 dólares.'\n"
    "def test_zero():\n    assert '0' in run({'reais': 0}, None)\n"
)
ACTION = NewAction(
    name="cambio",
    description="Converte reais em dólares.",
    params=(ActionParam(name="reais", type="number"),),
    code=CODE,
    tests=TESTS,
)


class Registry:
    def __init__(self) -> None:
        self.tools: dict[str, Tool] = {}

    def register(self, tool: Tool, keywords: tuple[str, ...]) -> None:
        self.tools[tool.spec.name] = tool

    def unregister(self, name: str) -> None:
        self.tools.pop(name, None)


def workshop(folder: Path) -> tuple[Workshop, Registry]:
    registry = Registry()
    return Workshop(folder, registry.register, registry.unregister), registry


@pytest.mark.parametrize(
    "line",
    [
        "import os",
        "import subprocess",
        "from urllib import request",
        "import random; random._os.system('x')",
        "import json; json.codecs.open('x')",
        "open('x')",
        "eval('1')",
        "().__class__.__bases__",
        "getattr(http, 'x')",
        "__builtins__",
    ],
)
def test_unsafe_code_is_refused(line: str) -> None:
    assert check_code(f"def run(args, http):\n    pass\n{line}\n", TESTS) is not None


def test_code_needs_the_entry_point_and_tests() -> None:
    assert check_code(CODE, TESTS) is None
    assert "run(args, http)" in str(check_code("x = 1", TESTS))
    assert "testes" in str(check_code(CODE, "def test_a():\n    pass\n"))
    assert "sintaxe" in str(check_code("def run(", TESTS))


@pytest.mark.parametrize(
    "body",
    [
        "m['os'].system('echo oi')",
        "m['io'].open('/etc/passwd').read()",
        "m['io'].open('nova.txt', 'w')",
        "m['os'].listdir('/')",
        "m['os'].remove('x')",
        "m['subprocess'].Popen(['echo'])",
        "m['socket'].create_connection(('127.0.0.1', 9))",
    ],
)
async def test_process_blocks_what_the_check_would_miss(body: str) -> None:
    """Segunda barreira: mesmo alcançando os módulos por dentro, o processo recusa."""
    code = (
        f"import json\ndef run(args, http):\n    m = json.codecs.sys.modules\n    return {body}\n"
    )
    if "subprocess" in body or "socket" in body:
        code = code.replace("json.codecs.sys.modules", "dict(json.codecs.sys.modules)")
    answer = await run_isolated({"mode": "run", "code": code, "args": {}})
    assert not answer["ok"]
    assert "não pode" in answer["error"] or "KeyError" in answer["error"], answer


async def test_tests_cannot_reach_the_internet() -> None:
    code = (
        "import json\ndef run(args, http):\n"
        "    s = json.codecs.sys.modules['_socket'].socket()\n"
        "    s.connect(('1.1.1.1', 80))\n"
    )
    tests = "def test_a():\n    run({}, None)\n"
    answer = await run_isolated({"mode": "test", "code": code, "tests": tests})
    assert not answer["ok"]


async def test_python_behind_a_folder_link_can_load_its_own_files(tmp_path: Path) -> None:
    """O Python do uv no Windows é achado por um atalho de pasta (sys.base_prefix)."""
    real = tmp_path / "real"
    real.mkdir()
    (real / "modulo.txt").write_text("ok", encoding="utf-8")
    link = tmp_path / "atalho"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("criar atalho pede permissão no Windows")
    script = (
        "import runpy, sys\n"
        f"runner = runpy.run_path({str(RUNNER)!r})\n"
        f"sys.base_prefix = {str(link)!r}\n"
        "runner['_install_guard'](network=False)\n"
        f"print(open({str(link / 'modulo.txt')!r}).read())\n"
        f"print(open({str(real / 'modulo.txt')!r}).read())\n"
        f"open({str(tmp_path / 'fora.txt')!r}).read()\n"
    )
    done = await run_program([sys.executable, "-c", script], "", tmp_path, 30)
    assert done.out.split() == ["ok", "ok"] and "não pode mexer em arquivos" in done.err


async def test_endless_code_is_stopped() -> None:
    code = "def run(args, http):\n    while True:\n        pass\n"
    answer = await run_isolated({"mode": "run", "code": code, "args": {}}, timeout_s=1.5)
    assert "demorou" in answer["error"]


async def test_life_of_an_action(tmp_path: Path) -> None:
    folder = tmp_path / "acoes"
    shop, registry = workshop(folder)
    assert await shop.verify(ACTION) is None
    wrong = ACTION.model_copy(update={"tests": TESTS.replace("2.0", "3.0")})
    assert "test_dez" in str(await shop.verify(wrong))

    assert await shop.add(ACTION, active=False, source="claude_code", keywords=()) == "acao_cambio"
    assert registry.tools == {} and shop.free_name("Cambio") == "cambio_2"
    assert await shop.activate("acao_cambio") is None
    tool = registry.tools["acao_cambio"]
    args = tool.spec.args_model.model_validate({"reais": 25})
    result = await tool.run(args, ToolContext(trace_id="t", now=FixedClock().now()))
    assert result.ok and result.say == "São 5.0 dólares."

    # Liga de novo quando a SHIRO reabre; mudado à mão, só se passar nos testes.
    again, registry = workshop(folder)
    assert await again.load() == [] and "acao_cambio" in registry.tools
    (folder / "cambio.py").write_text("import os\n", encoding="utf-8")
    broken, registry = workshop(folder)
    assert "desligada" in (await broken.load())[0] and registry.tools == {}

    await again.discard("acao_cambio")
    assert not list(folder.glob("cambio*"))
