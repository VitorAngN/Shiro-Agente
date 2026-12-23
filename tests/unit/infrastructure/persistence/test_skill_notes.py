"""Habilidades em notas do Obsidian: ida e volta, edição à mão e notas com erro."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from shiro.application.skills.service import Skills
from shiro.domain.skills.models import PAUSED, Skill, SkillStep
from shiro.infrastructure.persistence.skill_notes import (
    VaultRequestLog,
    VaultSkillStore,
    file_name,
    find_vault,
    parse_skill,
    render_skill,
)
from tests.fakes.agent import SAO_PAULO, FixedClock

NOW = datetime(2026, 12, 23, 13, 0, tzinfo=SAO_PAULO)
SKILL = Skill(
    "toca no spotify {x}",
    "Toca uma música.",
    (SkillStep("open_program", {"name": "Spotify"}), SkillStep("type_text", {"text": "{x}"})),
    NOW,
)


def test_note_round_trip() -> None:
    assert parse_skill(render_skill(SKILL), NOW) == SKILL
    windows = render_skill(SKILL).replace("\n", "\r\n")
    assert parse_skill(windows, NOW) == SKILL
    assert "json" in str(parse_skill('---\nnome: "x"\n---\nnada', NOW))
    assert "status" in str(parse_skill('---\nnome: "x"\nstatus: talvez\n---\n', NOW))


def test_file_names_are_safe_on_windows() -> None:
    assert file_name("abre http://a/b: já? {x}") == "abre http a b ja"
    assert file_name("con") == "habilidade con"


async def test_edits_made_in_obsidian_are_used_right_away(tmp_path: Path) -> None:
    store = VaultSkillStore(tmp_path / "Skills")
    skills = Skills(store, FixedClock(NOW), store.poll)
    await skills.load()
    await skills.store(SKILL)
    note = tmp_path / "Skills" / "toca no spotify.md"
    assert skills.match("toca no spotify Matuê") is not None

    text = note.read_text(encoding="utf-8").replace('"Spotify"', '"Deezer Desktop"')
    note.write_text(text, encoding="utf-8")
    calls = skills.match("toca no spotify Matuê")
    assert calls is not None and calls[0] == ("open_program", {"name": "Deezer Desktop"})

    await store.put(replace(SKILL, status=PAUSED))
    skills_again = Skills(store, FixedClock(NOW), store.poll)
    await skills_again.load()
    assert skills_again.match("toca no spotify Matuê") is None

    (tmp_path / "Skills" / "quebrada.md").write_text(
        '---\ntipo: habilidade\nnome: "quebrada"\n---\nsem passos', encoding="utf-8"
    )
    (tmp_path / "Skills" / "minhas ideias.md").write_text("texto livre", encoding="utf-8")
    assert len(skills_again.all()) == 1 and store.problems == [
        "quebrada.md: falta o bloco json com os passos"
    ]

    assert (await skills_again.forget("toca no spotify")).ok
    assert not note.exists() and (tmp_path / "Skills/Esquecidas/toca no spotify.md").exists()


def test_vault_is_found_only_without_doubt(tmp_path: Path) -> None:
    one, two = tmp_path / "um", tmp_path / "dois"
    one.mkdir()
    two.mkdir()
    listing = tmp_path / "obsidian" / "obsidian.json"
    listing.parent.mkdir()
    env = {"APPDATA": str(tmp_path)}
    assert find_vault("", env) == (None, "")
    assert "nenhum" in find_vault("auto", env)[1]
    listing.write_text(json.dumps({"vaults": {"a": {"path": str(one)}}}), encoding="utf-8")
    assert find_vault("auto", env) == (one, "")
    both = {"vaults": {"a": {"path": str(one)}, "b": {"path": str(two)}}}
    listing.write_text(json.dumps(both), encoding="utf-8")
    assert "mais de um" in find_vault("auto", env)[1]
    assert find_vault(str(two), env) == (two, "")
    assert "não achei" in find_vault(str(tmp_path / "x"), env)[1]


async def test_request_note_is_updated_in_place(tmp_path: Path) -> None:
    log = VaultRequestLog(tmp_path)
    note = await log.write("aprende a ver o dólar", NOW, "aprendendo", "Em andamento.", None)
    assert await log.write("aprende a ver o dólar", NOW, "aprendida", "[[dolar]]", note) == note
    files = list(tmp_path.glob("*.md"))  # noqa: ASYNC240
    assert len(files) == 1 and "status: aprendida" in files[0].read_text(encoding="utf-8")
