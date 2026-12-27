"""O trabalho de cada equipe numa nota do Obsidian (``<cofre>/Shiro/Equipe``)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from shiro.application.team.service import Team
from shiro.infrastructure.persistence.skill_notes import file_name, free_path, write_note


class VaultTeamLog:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    async def write(self, team: Team) -> None:
        await asyncio.to_thread(self._write, team)

    def _write(self, team: Team) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        parts = [
            "---\n"
            "tipo: equipe\n"
            f"data: {team.created.isoformat()}\n"
            "---\n\n"
            f"# Pedido\n\n{team.request}\n"
        ]
        for job in team.jobs:
            outcome = job.outcome
            who = f" ({outcome.agent})" if outcome is not None and outcome.agent else ""
            body = (outcome.details or outcome.summary) if outcome is not None else "Sem resultado."
            parts.append(f"## {job.task.title}\n\nStatus: {job.state}{who}\n\n{body}\n")
        name = f"{team.created:%Y-%m-%d} {file_name(team.request)}"
        write_note(free_path(self._folder, name), "\n".join(parts))
