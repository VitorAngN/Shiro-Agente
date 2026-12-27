"""Modo programação na montagem real: da frase falada até a mudança no editor (ADR-0030)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from shiro.application.devices.service import DeviceRegistry
from shiro.application.editor.session import EditorSession
from shiro.bootstrap.app import build_app
from shiro.bootstrap.tools import Desktop
from shiro.config.settings import Settings
from shiro.domain.models import Tier
from shiro.interfaces.api.editor import add_editor_routes
from tests.fakes.agent import FakeConfirmation, FakeProvider
from tests.fakes.clock import MovableClock
from tests.fakes.desktop import FakeProbe
from tests.unit.application.editor.test_editor import CODE, STATE, Brain
from tests.unit.interfaces.api.test_devices import MemoryStore

FOR = "total = 0\nfor i in range(3):\n    total += i\n"


async def test_spoken_change_reaches_the_editor(tmp_path: Path) -> None:
    brain = Brain(json.dumps({"say": "Virou um for.", "edits": [{"old": CODE, "new": FOR}]}))
    app = await build_app(
        Settings.model_validate(
            {"policy": {"read_only_mode": False}, "memory": {"enabled": False}}
        ),
        confirmation=FakeConfirmation(),
        database_path=":memory:",
        data_dir=tmp_path,
        desktop=Desktop(),
        local_llm=FakeProvider([]),
        code_brain=brain,
        probe=FakeProbe(),
    )
    try:
        assert app.editor is not None
        session = app.editor.session
        session.update(STATE)
        said = await app.agent.run_turn("Shiro, troca isso por um for")
        assert said.tier is Tier.T0
        assert said.text.startswith("Virou um for.")
        (command,) = await session.commands("janela-1", 1)
        assert command["text"] == FOR

        turn = asyncio.create_task(app.agent.run_turn("aceita"))
        (command,) = await session.commands("janela-1", 1)
        assert command["type"] == "accept"
        session.answered(command["id"], "accepted")
        assert (await turn).text == "Pronto, apliquei."

        assert "programo com você" in (await app.agent.run_turn("me acompanha")).text
        assert app.editor.companion.comments
        assert "nenhum erro" in (await app.agent.run_turn("quais são os erros?")).text
        await app.agent.run_turn("sai do modo programação")
        assert not (app.editor.companion.talking or app.editor.companion.errors)
    finally:
        await app.aclose()


def test_routes_only_for_this_pc_and_never_secrets() -> None:
    registry = DeviceRegistry(MemoryStore(), MovableClock())
    session = EditorSession()

    async def pair(name: str) -> tuple[str, dict[str, str]]:
        done = await registry.complete_pairing(registry.start_pairing().code, name)
        assert done is not None
        return done.device.id, {"Authorization": f"Bearer {done.token}"}

    pc_id, pc = asyncio.run(pair("Este PC"))
    _, phone = asyncio.run(pair("Celular"))
    api = FastAPI()
    api.state.registry = registry
    add_editor_routes(api, session, pc_id)
    body = {
        "client": "janela-1",
        "root": "/p",
        "path": "/p/a.py",
        "relative": "a.py",
        "language": "python",
        "text": CODE,
        "line": 3,
        "selection": None,
        "problems": [{"line": 2, "message": "ops"}],
    }
    with TestClient(api) as client:
        assert client.post("/v1/editor/state", json=body).status_code == 401
        assert client.post("/v1/editor/state", json=body, headers=phone).status_code == 403
        assert client.post("/v1/editor/state", json=body, headers=pc).json() == {"seen": True}
        state = session.current()
        assert state is not None and state.problems[0].line == 2
        session.propose(state, "novo")
        got = client.get("/v1/editor/commands", params={"client": "janela-1"}, headers=pc).json()
        found = got["commands"][0]
        reply = {"id": found["id"], "result": "rejected"}
        assert client.post("/v1/editor/answer", json=reply, headers=pc).json() == {"known": True}
        assert session.proposal is None
        secret = {**body, "path": "/p/.env", "relative": ".env"}
        assert client.post("/v1/editor/state", json=secret, headers=pc).json() == {"seen": False}
        assert session.current() is None
