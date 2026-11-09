"""Politiques du moteur (conception 4.5) : l'anticipation et l'arbitrage."""

import random
from collections.abc import Sequence
from typing import Protocol

from jidar.transcript import Marker, Transcript


def absolute_tick(transcript: Transcript, marker: Marker) -> int:
    """Le tick absolu d'un marqueur (conception 1) ; 0 pour le départ."""
    if marker.event_index < 0:
        return 0
    return transcript.absolute_tick(marker.event_index) + marker.boundary


class AnticipationPolicy(Protocol):
    """Faut-il chercher à produire la suite — prolonger le silence, ouvrir
    un silence, générer le segment suivant (spec III.3) ? Réinterrogée à
    chaque modification du transcript et à chaque avancée du présent."""

    def should_produce(self, transcript: Transcript, anticipation: Marker) -> bool: ...


class LeadAnticipation:
    """Produit la suite tant que l'anticipation a moins de `lead_ticks` ticks
    d'avance sur le présent."""

    def __init__(self, lead_ticks: int):
        if lead_ticks <= 0:
            raise ValueError("l'avance d'anticipation doit être strictement positive")
        self._lead_ticks = lead_ticks

    def should_produce(self, transcript: Transcript, anticipation: Marker) -> bool:
        lead = absolute_tick(transcript, anticipation) - absolute_tick(
            transcript, transcript.present
        )
        return lead < self._lead_ticks


class ArbitrationPolicy(Protocol):
    """Départage des actions de coupure de même nature à une même frontière
    (spec I.6) : renvoie le participant retenu parmi `candidates`."""

    def choose(self, candidates: Sequence[str], transcript: Transcript) -> str: ...


class UniformArbitration:
    """Tirage uniforme, reproductible : générateur initialisé par une
    graine, candidats ordonnés avant le tirage."""

    def __init__(self, seed: int = 0):
        self._random = random.Random(seed)

    def choose(self, candidates: Sequence[str], transcript: Transcript) -> str:
        return self._random.choice(sorted(candidates))
