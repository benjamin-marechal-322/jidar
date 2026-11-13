"""Protocole du participant spéculatif (LLM) : copie du transcript,
génération par segments et demandes d'action (spec III.1, III.2,
conception 3.5).
"""

from dataclasses import dataclass
from typing import Protocol

from jidar.participant.operation import ReplicaOperation

from .interruption import Interruption


@dataclass(frozen=True)
class LlmSegment:
    """Segment de génération (spec III.1) : un texte brut coupé entre deux mots
    — un segment qui prolonge la locution commence par une espace — et s'il
    est le dernier de la locution (`final`). Un segment vide n'est permis que
    s'il est final : il termine la locution sans rien ajouter ; le moteur
    refuse un segment vide non final.
    """

    text: str
    final: bool


class RequestCancelled(Exception):
    """L'appel en cours (`ask` ou `generate`) a été annulé par `cancel()` : il
    n'a pas de réponse."""


class SpeculativeParticipant(Protocol):
    """Protocole du participant LLM (conception 3.5, 7.6) : trois méthodes
    synchrones — un appel bloque le temps de la réponse —, et `cancel`,
    appelée depuis un autre fil pour annuler une demande. Le pilote passe à
    `ask` et `generate` le numéro de la demande du moteur (`request_id`) ;
    sans numéro, la demande ne peut pas être annulée.
    L'asynchronisme (appels concurrents, réponses ignorées après une
    troncature) est une couche du moteur, pas du participant.

    La copie reçoit le contenu dès qu'il est ajouté, futur anticipé compris,
    et les troncatures quand l'anticipation est jetée.
    """

    participant_id: str

    def apply(self, operation: ReplicaOperation) -> None:
        """Applique une opération à la copie du transcript."""
        ...

    def generate(self, request_id: int | None = None) -> LlmSegment:
        """« Que veux-tu dire ? » : le segment suivant de la locution (spec III.1)."""
        ...

    def ask(
        self, event_index: int, start: int, end: int, request_id: int | None = None
    ) -> list[Interruption]:
        """« Veux-tu agir ? » sur le lot des ticks `[start, end[` de l'événement
        (spec III.2) : les actions proposées, chacune à une frontière de
        `]start, end]` ; la liste vide signifie « ne pas agir ».
        """
        ...

    def cancel(self, request_id: int) -> None:
        """Annule la demande n° `request_id` : en cours, son appel lève
        `RequestCancelled` ; pas encore commencée, son appel le lèvera
        d'emblée. Appelable depuis n'importe quel fil. Les numéros des demandes
        croissent : une annulation qui vise une demande déjà finie est oubliée
        à la demande suivante."""
        ...
