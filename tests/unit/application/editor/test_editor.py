"""Modo programação: conversa, proposta, marcas e avisos em tempo real (ADR-0030)."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import pytest

from shiro.application.editor.coder import NOT_FOR_ME, CodeAssistant, read_answer
from shiro.application.editor.companion import Companion
from shiro.application.editor.session import EditorSession
from shiro.application.editor.tools import ChangeRules, CodeRules
from shiro.domain.editor.models import (
    Edit,
    EditError,
    EditorState,
    Problem,
    apply_edits,
    is_secret_path,
)
from shiro.domain.ports import LLMError

CODE = "total = 0\ni = 0\nwhile i < 3:\n    total += i\n    i += 1\n"
STATE = EditorState("janela-1", "/p", "/p/a.py", "a.py", "python", CODE, 3)


class Brain:
    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []
        self.roots: list[str | None] = []

    async def answer(self, rules: str, prompt: str, root: str | None) -> str:
        self.roots.append(root)
        return await self.quick(rules, prompt)

    async def quick(self, rules: str, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.answers:
            raise LLMError("sem resposta")
        return self.answers.pop(0)


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def answer(say: str = "", edits: object = (), notes: object = ()) -> str:
    return json.dumps({"say": say, "edits": edits, "notes": notes})


def test_edits_need_one_clear_place() -> None:
    changed = apply_edits(STATE, (Edit("    i += 1\n", "    i += 2\n"),))
    assert isinstance(changed, str)
    assert "i += 2" in changed
    assert isinstance(apply_edits(STATE, (Edit("nada disso", "x"),)), EditError)
    assert isinstance(apply_edits(STATE, (Edit("total", "soma"),)), EditError)  # aparece 2 vezes
    chosen = replace(STATE, selected="    total += i\n", selection=(4, 4))
    assert apply_edits(chosen, (Edit("total", "soma"),)) == CODE.replace("    total", "    soma")


@pytest.mark.parametrize("path", [".env", "a/.env.local", "C:\\x\\id_rsa", "k/server.PEM"])
def test_secret_files(path: str) -> None:
    assert is_secret_path(path)
    assert not is_secret_path("src/environment.py")


def test_answer_out_of_format_is_spoken_but_not_as_comment() -> None:
    assert read_answer("Está bom.")[0] == "Está bom."
    assert read_answer("Está bom.", strict=True)[0] == ""
    assert read_answer("```json\n" + answer("oi") + "\n```")[0] == "oi"


async def test_change_is_proposed_accepted_and_undone() -> None:
    session = EditorSession()
    session.update(STATE)
    edits = [{"old": CODE, "new": "total = sum(range(3))\n"}]
    brain = Brain(answer("Troquei.", edits, [{"line": 1, "text": "agora soma"}]))
    result = await CodeAssistant(session, brain).ask("troca isso por sum")
    assert result.ok
    assert "3| while i < 3:" in brain.prompts[0]
    sent = await session.commands("janela-1", 0.1)
    assert [c["type"] for c in sent] == ["propose", "notes"]
    assert sent[0]["base"] == CODE

    for accept, kind, reply in ((session.decide(True), "accept", "accepted"),):
        task = asyncio.create_task(accept)
        command = (await session.commands("janela-1", 1))[0]
        assert command["type"] == kind
        assert session.answered(command["id"], reply)
        assert await task == reply
    assert session.proposal is None
    task = asyncio.create_task(session.undo())
    command = (await session.commands("janela-1", 1))[0]
    session.answered(command["id"], "undone")
    assert await task == "undone"
    assert await session.undo() == "none"


async def test_bad_change_gets_one_more_try_and_talk_is_remembered() -> None:
    session = EditorSession()
    session.update(STATE)
    bad = answer("Pronto.", [{"old": "não existe", "new": "x"}])
    good = answer("Pronto.", [{"old": "i < 3", "new": "i < 4"}])
    brain = Brain(bad, good, answer("Porque sim."))
    coder = CodeAssistant(session, brain)
    assert (await coder.ask("muda para 4")).ok
    assert "não existe no arquivo" in brain.prompts[1]
    await coder.ask("por quê?", project=True)
    assert "muda para 4" in brain.prompts[2]
    assert brain.roots == [None, None, "/p"]


async def test_without_editor_or_ai() -> None:
    session = EditorSession()
    assert not (await CodeAssistant(session, Brain()).ask("explica")).ok
    session.update(STATE)
    assert not (await CodeAssistant(session, Brain()).ask("explica")).ok


def companion(brain: Brain) -> tuple[EditorSession, Companion, Clock, list[str]]:
    clock = Clock()
    said: list[str] = []

    async def say(text: str) -> None:
        said.append(text)

    session = EditorSession(clock)
    return session, Companion(session, CodeAssistant(session, brain), say, clock=clock), clock, said


async def test_new_error_is_told_once_after_a_pause() -> None:
    session, helper, clock, said = companion(Brain("falta fechar o parêntese."))
    old = Problem(1, "erro antigo")
    session.update(replace(STATE, problems=(old,)))
    helper.switch(errors=True)
    clock.now += 10
    await helper.tick()
    assert said == []  # já estava lá

    broken = replace(STATE, text=CODE + "print(", problems=(old, Problem(6, "'(' was not closed")))
    session.update(broken)
    clock.now += 1
    await helper.tick()
    assert said == []  # ainda digitando
    clock.now += 6
    await helper.tick()
    await helper.tick()
    assert said == ["Linha 6: falta fechar o parêntese."]

    fixed = replace(STATE, problems=(old,))
    session.update(fixed)  # sumiu e voltou enquanto digitava
    session.update(broken)
    clock.now += 6
    await helper.tick()
    assert len(said) == 1
    session.update(fixed)
    clock.now += 90
    session.update(broken)  # voltou bem depois: sem IA, fala a mensagem do editor
    clock.now += 6
    await helper.tick()
    assert said[1] == "Linha 6: '(' was not closed"


async def test_comment_only_in_pauses_and_with_interval() -> None:
    session, helper, clock, said = companion(Brain(answer("Isso não para."), answer(""), answer()))
    session.update(STATE)
    helper.switch(comments=True)
    clock.now += 20
    await helper.tick()
    assert said == []  # nada mudou desde que ligou
    session.update(replace(STATE, text=CODE + "x = 1\n"))
    clock.now += 3
    await helper.tick()
    assert said == []
    clock.now += 6
    await helper.tick()
    assert said == ["Isso não para."]
    session.update(replace(STATE, text=CODE + "x = 2\n"))
    clock.now += 10
    await helper.tick()
    assert len(helper._coder._brain.answers) == 2  # type: ignore[attr-defined]
    helper.switch(comments=False)


def test_rules_depend_on_the_editor() -> None:
    session, helper, clock, _ = companion(Brain())
    code, change = CodeRules(session, helper), ChangeRules(session)
    assert code("explica essa função") is None  # VS Code fechado
    session.update(STATE)
    for text in (
        "Troca isso por um for",
        "Shiro, explica essa função",
        "o que você acha?",
        "o que você acha disso?",
        "corrige esse erro",
        "onde está o erro?",
        "pode refatorar essa classe?",
    ):
        found = code(text)
        assert found is not None, text
        assert found[0][0] == "ask_code", text
    asked = code("quem usa essa função no projeto") or code("explica essa função no projeto")
    assert asked == [("ask_code", {"request": "explica essa função no projeto", "project": True})]
    assert code("quais são os erros") == [("code_problems", {})]
    assert code("coloca uma música") is None
    assert code("e se a lista vier vazia?") is None
    assert change("aceita") is None

    helper.talking = True
    assert code("e se a lista vier vazia?") is not None
    assert code("pesquisa o preço do dólar") is None
    clock.now += 60
    assert code("explica essa função") is None  # o editor sumiu


def test_accept_only_with_a_proposal() -> None:
    session = EditorSession()
    session.update(STATE)
    change = ChangeRules(session)
    assert change("me acompanha") == [
        ("code_mode", {"talking": True, "errors": True, "comments": True})
    ]
    assert change("limpa as marcas") == [("code_change", {"action": "clear"})]
    session.propose(STATE, "x")
    assert change("aceita") == [("code_change", {"action": "accept"})]
    assert change("Pode aplicar a mudança") == [("code_change", {"action": "accept"})]
    assert change("não gostei") == [("code_change", {"action": "reject"})]
    session.leave("janela-1")
    assert change("aceita") is None


async def test_open_talk_can_ignore_and_keeps_the_thread_across_files() -> None:
    session = EditorSession()
    session.update(STATE)
    brain = Brain('{"ignore": true}', answer("Testa a lista vazia."), answer("Isso mesmo."))
    coder = CodeAssistant(session, brain)
    assert (await coder.ask("olha o gol", casual=True)).content == NOT_FOR_ME
    await coder.ask("o que eu faço agora?", casual=True)
    session.update(replace(STATE, path="/p/b.py", relative="b.py"))
    await coder.ask("então vou fazer isso", casual=True)
    assert "olha o gol" not in brain.prompts[2]
    assert "Testa a lista vazia." in brain.prompts[2]
