"""Conversa aberta: no modo programação, falar sem chamar pelo nome (ADR-0031).

Com o microfone aberto, o perigo é ela responder à própria voz ou a um barulho. Aqui se
decide o que fazer com cada frase ouvida sem o nome.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from enum import Enum

from shiro.domain.text import normalize

STOP_ONLY = re.compile(
    r"^(?:pode\s+)?(?:para|pare|parar|pausa|pause|pausar|chega|silencio|quieta|espera|stop|cala)"
    r"(?:\s+(?:de\s+(?:ler|falar)|a\s+leitura|a\s+boca|ai|um pouco|por favor|por aqui))*$"
)
_ECHO = 0.6  # tantas palavras iguais às que ela acabou de falar: é a voz dela
_ECHO_WHILE_SPEAKING = 0.34  # falando, o eco chega picado: só passa frase bem diferente


class Move(Enum):
    ANSWER = "answer"
    LATER = "later"  # ela está pensando ou falando: responde em seguida
    STOP = "stop"
    IGNORE = "ignore"


def overlap(heard: str, speech: str) -> float:
    """Quanto do que o microfone ouviu está na fala dela (0 a 1)."""
    every = normalize(heard).split()
    # "e", "eu", "que" aparecem em qualquer frase: contam só as palavras com conteúdo.
    words = [word for word in every if len(word) >= 4] or every
    if not words:
        return 0.0
    said = set(normalize(speech).split())
    return sum(word in said for word in words) / len(words)


def decide(
    text: str,
    *,
    speaking: bool,
    busy: bool,
    speech: str,
    known: Callable[[str], bool],
) -> Move:
    """``speech``: o que ela fala agora ou acabou de falar. ``known``: é um comando pronto?"""
    command = normalize(text)
    if STOP_ONLY.match(command):
        return Move.STOP if speaking and overlap(text, speech) < 1 else Move.IGNORE
    if len(command.split()) < 2 and not known(text):
        return Move.IGNORE  # palavra solta quase sempre é barulho; "aceita" é comando
    if overlap(text, speech) >= (_ECHO_WHILE_SPEAKING if speaking else _ECHO):
        return Move.IGNORE
    return Move.LATER if speaking or busy else Move.ANSWER
