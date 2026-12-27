"""Agentes de pesquisa e de código; o de código usa um repositório git de verdade."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from shiro.application.team.service import Task
from shiro.domain.ports import LLMError
from shiro.infrastructure.llm.gemini import WebAnswer
from shiro.infrastructure.llm.terminal import Finished, run_program
from shiro.infrastructure.team.workers import CodeWorker, Project, ResearchWorker

CODE = Task(title="Arruma o olá!", kind="codigo", project="site", instructions="corrija")
CHECK = f'"{sys.executable}" confere.py' if sys.platform != "win32" else "python confere.py"


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=folder,
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    folder = tmp_path / "site"
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    git(folder, "config", "user.name", "Dona")
    git(folder, "config", "user.email", "dona@example.com")
    (folder / "ola.txt").write_text("oi", encoding="utf-8")
    (folder / "confere.py").write_text(
        "import sys; sys.exit(open('ola.txt').read() != 'certo')", encoding="utf-8"
    )
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "início")
    return folder


def answer(text: str, *, error: bool = False) -> Finished:
    return Finished(0, json.dumps({"result": text, "is_error": error}), "")


class Claude:
    """No lugar do programa: cada chamada roda uma edição na pasta de trabalho."""

    def __init__(self, *edits: Callable[[Path], object]) -> None:
        self.edits = list(edits)
        self.commands: list[list[str]] = []
        self.prompts: list[str] = []

    async def __call__(
        self, command: Sequence[str], text: str, cwd: Path, timeout_s: float
    ) -> Finished:
        if command[0] != "claude":
            return await run_program(command, text, cwd, timeout_s)
        self.commands.append(list(command))
        self.prompts.append(text)
        self.edits.pop(0)(cwd)
        return answer("Troquei o texto.\n\nMudei o ola.txt.")


def write(value: str) -> Callable[[Path], object]:
    return lambda folder: (folder / "ola.txt").write_text(value, encoding="utf-8")


def worker(repo: Path, claude: Claude, check: str = CHECK) -> CodeWorker:
    return CodeWorker("claude", {"site": Project(repo, check)}, repo.parent / "copias", run=claude)


async def test_change_goes_to_a_branch_after_one_correction(repo: Path) -> None:
    claude = Claude(write("errado"), write("certo"))
    outcome = await worker(repo, claude).run(CODE)
    assert outcome.ok and "os testes passaram" in outcome.summary
    assert "conferência falhou" in claude.prompts[1]

    branch = git(repo, "branch", "--list", "shiro/*", "--format=%(refname:short)")
    assert branch.startswith("shiro/arruma-o-ola-")
    assert git(repo, "show", f"{branch}:ola.txt") == "certo"
    message = git(repo, "log", "-1", "--format=%an|%B", branch)
    assert message == "Dona|Arruma o olá!"  # autoria da pessoa, sem assinatura de IA
    # O projeto da pessoa não muda e a cópia some.
    assert (repo / "ola.txt").read_text(encoding="utf-8") == "oi"
    assert (
        git(repo, "status", "--porcelain") == ""
        and len(git(repo, "worktree", "list").splitlines()) == 1
    )

    tools = claude.commands[0][claude.commands[0].index("--tools") + 1]
    assert "Bash" not in tools and "--restricted" in claude.commands[0]


async def test_failing_tests_are_reported_but_the_branch_stays(repo: Path) -> None:
    outcome = await worker(repo, Claude(write("a"), write("b"))).run(CODE)
    assert not outcome.ok and "testes falharam" in outcome.summary
    assert git(repo, "branch", "--list", "shiro/*")


async def test_nothing_changed_or_agent_error_leaves_no_branch(repo: Path) -> None:
    outcome = await worker(repo, Claude(lambda _f: None), check="").run(CODE)
    assert not outcome.ok and "não mudou" in outcome.summary

    async def broken(command: Sequence[str], text: str, cwd: Path, timeout_s: float) -> Finished:
        return answer("You've hit your session limit", error=True)

    failing = CodeWorker("claude", {"site": Project(repo)}, repo.parent / "copias", run=broken)
    with pytest.raises(LLMError, match="session limit"):
        await failing.run(CODE)
    assert git(repo, "branch", "--list", "shiro/*") == ""


async def test_research_falls_back_to_gemini() -> None:
    class Search:
        async def search(self, query: str) -> WebAnswer:
            return WebAnswer(text="A mais nova é a X.", sources=(("site", "https://a.b"),))

    async def limited(command: Sequence[str], text: str, cwd: Path, timeout_s: float) -> Finished:
        assert "WebSearch,WebFetch" in command
        return answer("usage limit reached", error=True)

    task = Task(title="placas", kind="pesquisa", instructions="qual a mais nova?")
    outcome = await ResearchWorker("claude", Search(), run=limited).run(task)
    assert outcome.agent == "gemini" and "https://a.b" in outcome.details
    with pytest.raises(LLMError):
        await ResearchWorker("claude", None, run=limited).run(task)
