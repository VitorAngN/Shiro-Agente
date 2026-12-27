"""Rotas da extensão do VS Code (ADR-0030). Só aparelho pareado; a extensão usa a chave do PC."""

from __future__ import annotations

from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from shiro.application.editor.session import EditorSession
from shiro.domain.devices.models import Device
from shiro.domain.editor.models import MAX_FILE, EditorState, Problem, is_secret_path
from shiro.interfaces.api.devices import require_device

_WAIT_S = 15.0
_CLIENT = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


class ProblemBody(BaseModel):
    line: int = Field(ge=1)
    message: str = Field(max_length=2000)
    error: bool = True


class StateBody(BaseModel):
    client: str = _CLIENT
    root: str = Field(max_length=1000)
    path: str = Field(max_length=1000)
    relative: str = Field(max_length=1000)
    language: str = Field(max_length=60)
    text: str = Field(max_length=MAX_FILE)
    line: int = Field(ge=1)
    selection: tuple[int, int] | None = None
    selected: str = Field(default="", max_length=MAX_FILE)
    problems: list[ProblemBody] = Field(default_factory=list[ProblemBody], max_length=100)
    focused: bool = True


class LeaveBody(BaseModel):
    client: str = _CLIENT


class AnswerBody(BaseModel):
    id: str = Field(max_length=64)
    result: str = Field(pattern="^(accepted|rejected|changed|undone)$")


def add_editor_routes(api: FastAPI, session: EditorSession, local_device_id: str) -> None:
    async def this_pc(request: Request) -> Device:
        device = await require_device(request)
        if not local_device_id or device.id != local_device_id:
            raise HTTPException(status_code=403, detail="só o editor deste PC")
        return device

    local = Depends(this_pc)

    @api.post("/v1/editor/state", dependencies=[local])
    async def state(body: StateBody) -> dict[str, bool]:
        if is_secret_path(body.path):
            session.leave(body.client)
            return {"seen": False}
        session.update(
            EditorState(
                client=body.client,
                root=body.root,
                path=body.path,
                relative=body.relative,
                language=body.language,
                text=body.text,
                line=body.line,
                selection=body.selection,
                selected=body.selected,
                problems=tuple(Problem(p.line, p.message, p.error) for p in body.problems),
                focused=body.focused,
            )
        )
        return {"seen": True}

    @api.post("/v1/editor/leave", dependencies=[local])
    async def leave(body: LeaveBody) -> dict[str, bool]:
        session.leave(body.client)
        return {"left": True}

    @api.get("/v1/editor/commands", dependencies=[local])
    async def commands(client: str) -> dict[str, list[dict[str, Any]]]:
        return {"commands": await session.commands(client[:64], _WAIT_S)}

    @api.post("/v1/editor/answer", dependencies=[local])
    async def answer(body: AnswerBody) -> dict[str, bool]:
        return {"known": session.answered(body.id, body.result)}
