"""Habilidades e pedidos como notas do Obsidian (ADR-0028).

Cada habilidade é um ``.md`` em ``<cofre>/Shiro/Skills`` que dá para ler e editar à mão:
os passos ficam no bloco ``json``. Mudou a nota, a SHIRO usa a versão nova no pedido
seguinte. Os pedidos de aprendizado ficam em ``<cofre>/Shiro/Pedidos``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from shiro.application.skills.service import parse_steps, skill_key
from shiro.domain.skills.models import ACTIVE, STATUSES, Skill
from shiro.domain.text import normalize

log = logging.getLogger(__name__)

_FRONT = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.DOTALL)
_STEPS = re.compile(r"```json\s*\n(.*?)```", re.DOTALL)
_MAX_NOTE = 100_000


def find_vault(setting: str, env: Mapping[str, str] | None = None) -> tuple[Path | None, str]:
    """(pasta do cofre, problema). "auto" só escolhe sozinho se houver um cofre só."""
    setting = setting.strip()
    if not setting:
        return None, ""
    if setting != "auto":
        folder = Path(setting).expanduser()
        if folder.is_dir():
            return folder, ""
        return None, "habilidades: não achei a pasta do Obsidian do shiro.toml ([skills] vault)"
    values = os.environ if env is None else env
    base = values.get("APPDATA") or str(Path.home() / ".config")
    try:
        data = json.loads((Path(base) / "obsidian" / "obsidian.json").read_text(encoding="utf-8"))
        folders = [Path(v["path"]) for v in data["vaults"].values()]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        folders = []
    folders = [folder for folder in folders if folder.is_dir()]
    if len(folders) == 1:
        return folders[0], ""
    why = "não achei nenhum cofre" if not folders else "há mais de um cofre"
    return None, f"habilidades: {why} do Obsidian; ponha o caminho em [skills] vault"


def file_name(name: str) -> str:
    """Nome de arquivo seguro no Windows (sem ``/``, ``:``, nomes reservados)."""
    plain = re.sub(r"[^a-z0-9]+", " ", normalize(name.replace("{x}", ""))).strip()[:80].strip()
    return f"habilidade {plain}".strip() if len(plain) < 5 else plain


def _quoted(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def front_matter(text: str) -> tuple[dict[str, str], str]:
    match = _FRONT.match(text.lstrip("\ufeff"))
    if match is None:
        return {}, text
    fields: dict[str, str] = {}
    for line in match[1].splitlines():
        key, colon, value = line.partition(":")
        if not colon or line[:1].isspace():
            continue
        value = value.strip()
        if value.startswith('"'):
            try:
                value = str(json.loads(value))
            except json.JSONDecodeError:
                value = value.strip('"')
        fields[key.strip()] = value.strip("'")
    return fields, match[2]


def render_skill(skill: Skill) -> str:
    steps = json.dumps(
        [{"tool": s.tool, "args": s.args} for s in skill.steps], ensure_ascii=False, indent=2
    )
    spoken = skill.name.replace("{x}", "(o que você quiser)")
    return (
        "---\n"
        "tipo: habilidade\n"
        f"nome: {_quoted(skill.name)}\n"
        f"status: {skill.status}\n"
        f"origem: {_quoted(skill.source)}\n"
        f"criada: {skill.created_at.isoformat()}\n"
        "---\n\n"
        f"# {skill.name}\n\n"
        f"{skill.description or 'Sem descrição.'}\n\n"
        f"Para usar, fale: “{spoken}”.\n\n"
        "## Passos\n\n"
        f"```json\n{steps}\n```\n\n"
        "Status: `ativa` (vale), `aguardando` (falta aprovar) ou `pausada`.\n"
    )


def parse_skill(text: str, fallback_date: datetime) -> Skill | str:
    fields, body = front_matter(text)
    if not fields.get("nome"):
        return "falta o campo nome"
    status = fields.get("status", ACTIVE)
    if status not in STATUSES:
        return f"status desconhecido: {status}"
    block = _STEPS.search(body)
    if block is None:
        return "falta o bloco json com os passos"
    steps = parse_steps(block[1])
    if isinstance(steps, str):
        return steps
    try:
        created = datetime.fromisoformat(fields.get("criada", ""))
    except ValueError:
        created = fallback_date
    if created.tzinfo is None:
        created = created.astimezone()
    lines = [line.strip() for line in body.splitlines()]
    about = next((s for s in lines if s and not s.startswith(("#", "`", "Para usar"))), "")
    description = "" if about == "Sem descrição." else about[:200]
    key = skill_key(fields["nome"])
    return Skill(key, description, steps, created, status, fields.get("origem", "nota"))


class VaultSkillStore:
    """Porta ``SkillStore`` em cima das notas; ``poll`` relê só o que mudou no disco."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._stamp: tuple[tuple[str, int, int], ...] | None = None
        self._files: dict[str, Path] = {}
        self.problems: list[str] = []

    def _look(self) -> tuple[tuple[str, int, int], ...]:
        found: list[tuple[str, int, int]] = []
        for path in sorted(self.folder.glob("*.md")):
            try:
                info = path.stat()
            except OSError:
                continue
            found.append((path.name, info.st_mtime_ns, info.st_size))
        return tuple(found)

    def poll(self) -> list[Skill] | None:
        """As habilidades, se alguma nota mudou desde a última vez; senão ``None``."""
        stamp = self._look()
        if stamp == self._stamp:
            return None
        self._stamp = stamp
        return self._read()

    def _read(self) -> list[Skill]:
        skills: dict[str, Skill] = {}
        self._files, self.problems = {}, []
        for path in sorted(self.folder.glob("*.md")):
            try:
                info = path.stat()
                if info.st_size > _MAX_NOTE:
                    continue
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                self.problems.append(f"{path.name}: não consegui ler ({type(exc).__name__})")
                continue
            if front_matter(text)[0].get("tipo") != "habilidade":
                continue  # outra nota que a pessoa pôs na pasta
            skill = parse_skill(text, datetime.fromtimestamp(info.st_mtime).astimezone())
            if isinstance(skill, str):
                self.problems.append(f"{path.name}: {skill}")
            elif skill.name in skills:
                self.problems.append(f"{path.name}: nome repetido ({skill.name})")
            else:
                skills[skill.name] = skill
                self._files[skill.name] = path
        for problem in self.problems:
            log.warning("habilidade ignorada: %s", problem)
        return list(skills.values())

    async def all(self) -> list[Skill]:
        self._stamp = self._look()
        return await asyncio.to_thread(self._read)

    async def put(self, skill: Skill) -> None:
        await asyncio.to_thread(self._write, skill)

    def _write(self, skill: Skill) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self._files.get(skill.name)
        if path is None:
            path = free_path(self.folder, file_name(skill.name))
        write_note(path, render_skill(skill))
        self._files[skill.name] = path
        self._stamp = self._look()

    async def remove(self, name: str) -> bool:
        path = self._files.pop(name, None)
        if path is None:
            return False
        # Vai para uma subpasta, não some: a nota pode ter anotações da pessoa.
        trash = self.folder / "Esquecidas"

        def move() -> None:
            trash.mkdir(exist_ok=True)
            path.replace(free_path(trash, path.stem))

        await asyncio.to_thread(move)
        self._stamp = self._look()
        return True


def free_path(folder: Path, stem: str) -> Path:
    path, number = folder / f"{stem}.md", 2
    while path.exists():
        path, number = folder / f"{stem} {number}.md", number + 1
    return path


def write_note(path: Path, text: str) -> None:
    """Escreve de uma vez: o Obsidian nunca vê a nota pela metade."""
    partial = path.with_suffix(".tmp")
    partial.write_text(text, encoding="utf-8", newline="\n")
    partial.replace(path)


class VaultRequestLog:
    """Um pedido de aprendizado por nota, com o que aconteceu."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    async def write(
        self, request: str, created: datetime, status: str, details: str, note: str | None
    ) -> str:
        def save() -> str:
            self._folder.mkdir(parents=True, exist_ok=True)
            path = (
                self._folder / note
                if note
                else free_path(self._folder, f"{created:%Y-%m-%d} {file_name(request)}")
            )
            write_note(
                path,
                "---\n"
                "tipo: pedido\n"
                f"status: {status}\n"
                f"data: {created.isoformat()}\n"
                "---\n\n"
                f"# Pedido\n\n{request}\n\n## Resultado\n\n{details}\n",
            )
            return path.name

        return await asyncio.to_thread(save)
