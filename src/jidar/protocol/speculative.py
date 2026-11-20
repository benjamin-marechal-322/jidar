"""Protocole de la voie spéculative (spec III.1, III.2, conception 3.5) : ce
que le moteur demande à un participant LLM (`SpeculativeParticipant`) et
ce qu'il en reçoit — un segment de locution (`LlmSegment`), des actions
proposées (`Interruption`)."""

from dataclasses import dataclass, field
from typing import Any, Protocol

from .action import Action, payload_error
from .operation import ReplicaOperation


@dataclass(frozen=True)
class Interruption:
    """Une action proposée par un LLM en réponse à une demande (spec III.2).

    `boundary` est la frontière de l'événement interrogé où l'action se
    joue — à l'issue du tick `boundary - 1` ; pour une demande sur le lot
    `[start, end[`, elle est dans `]start, end]`. Le moteur coupe au marqueur
    `(événement, boundary)`. `payload` : celui de l'action (conception 3.3).
    La construction refuse une frontière avant le premier tick — une action
    se joue à une frontière ≥ 1 — et une charge utile mal formée.
    """

    boundary: int
    kind: Action
    payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.boundary, int) or self.boundary < 1:
            raise ValueError(f"une action se joue à une frontière ≥ 1 : {self.boundary!r}")
        if not isinstance(self.kind, Action):
            raise ValueError(f"action inconnue : {self.kind!r}")
        error = payload_error(self.kind, self.payload)
        if error:
            raise ValueError(error)


@dataclass(frozen=True)
class LlmSegment:
    """Segment de génération (spec III.1) : un texte brut coupé entre deux mots
    — un segment qui prolonge la locution commence par une espace — et s'il
    est le dernier de la locution (`final`). Un segment vide n'est permis que
    s'il est final : il termine la locution sans rien ajouter ; la
    construction refuse un segment vide non final.
    """

    text: str
    final: bool

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise ValueError(f"le texte d'un segment est une chaîne : {self.text!r}")
        if not self.text.strip() and not self.final:
            raise ValueError("un segment vide n'est permis que s'il est final")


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
