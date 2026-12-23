"""Leitura em voz alta: idioma que fica, retomar de onde parou e começar num parágrafo."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from shiro.application.control.rules import OngoingReading, reading_rule
from shiro.domain.models import ToolResult
from shiro.infrastructure.tools.control import ReadAloudTool, Spot
from tests.unit.infrastructure.tools.test_control import CTX, FakeControl


class Vision:
    def __init__(self, *pages: str) -> None:
        self.pages: Iterator[str] = iter(pages)
        self.asked: list[str | None] = []

    async def locate(self, png: bytes, target: str) -> Spot | None:
        return None

    async def describe(self, png: bytes, question: str) -> str:
        raise AssertionError(question)

    async def read_text(self, png: bytes, translate_to: str | None) -> str:
        self.asked.append(translate_to)
        return next(self.pages)


async def read(tool: ReadAloudTool, **kwargs: object) -> ToolResult:
    return await tool.run(tool.spec.args_model(**kwargs), CTX)


async def test_language_stays_until_the_original_is_asked() -> None:
    vision = Vision("Um.", "Dois.", "Three.", "Four.")
    tool = ReadAloudTool(FakeControl(), vision)
    await read(tool, translate_to="português")
    await read(tool)  # "lê essa página", outra vez
    await read(tool, again=True, original=True)
    await read(tool, next_page=True)
    assert vision.asked == ["português", "português", None, None]


async def test_paragraph_mode_does_not_leak_into_the_next_page_read() -> None:
    tool = ReadAloudTool(FakeControl(), Vision("A.\n\nB.", "C.\n\nD."))
    assert (await read(tool, unit="paragrafo")).say == "A."
    assert (await read(tool)).say == "C.\n\nD."


async def test_continue_resumes_the_interrupted_sentence() -> None:
    control = FakeControl()
    tool = ReadAloudTool(control, Vision("Página um inteira.", "Página dois."))
    await read(tool)
    tool.memory.cut("um inteira.")
    assert (await read(tool, advance=True)).say == "um inteira."
    assert control.calls == []  # não virou a página
    assert (await read(tool, advance=True)).say == "Página dois."


async def test_starting_at_a_paragraph() -> None:
    vision = Vision("A.\n\nB.\n\nC.")
    tool = ReadAloudTool(FakeControl(), vision)
    assert (await read(tool, from_paragraph=2, unit="pagina")).say == "B.\n\nC."
    assert (await read(tool, from_paragraph=3, unit="paragrafo")).say == "C. (Fim da página.)"
    assert len(vision.asked) == 1  # mesma página: da memória
    failed = await read(tool, from_paragraph=9)
    assert not failed.ok and "3 parágrafos" in failed.content


@pytest.mark.parametrize(
    ("text", "args"),
    [
        ("lê a partir do parágrafo 3", {"from_paragraph": 3, "unit": "pagina"}),
        ("Shiro, continua do terceiro parágrafo", {"from_paragraph": 3, "unit": "pagina"}),
        ("volta pro parágrafo dois", {"from_paragraph": 2, "unit": "pagina"}),
        ("lê o parágrafo 5", {"from_paragraph": 5, "unit": "paragrafo"}),
        (
            "leia a partir do segundo parágrafo em português",
            {"from_paragraph": 2, "unit": "pagina", "translate_to": "português"},
        ),
        ("continua de onde parou", {"advance": True}),
        ("volta de onde você parou", {"advance": True}),
        ("retoma a leitura", {"advance": True}),
        ("lê essa página no original", {"original": True}),
        ("lê a página sem tradução", {"original": True}),
        ("próximo parágrafo", {"advance": True, "unit": "paragrafo"}),
        ("lê parágrafo por parágrafo", {"unit": "paragrafo"}),
    ],
)
def test_phrases(text: str, args: dict[str, object]) -> None:
    assert reading_rule(text) == [("read_aloud", args)]


def test_continue_belongs_to_the_music_without_a_reading() -> None:
    assert OngoingReading(lambda: False)("continua") is None
    assert OngoingReading(lambda: True)("continua") == [("read_aloud", {"advance": True})]
    assert OngoingReading(lambda: True)("para de traduzir") == [
        ("read_aloud", {"again": True, "original": True})
    ]
    assert OngoingReading(lambda: True)("abre o Spotify") is None
