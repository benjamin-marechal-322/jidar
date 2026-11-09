"""Participant spéculatif scripté (phase 2, conception 3.6) : la réalisation
déterministe du protocole de la voie spéculative, sans aléa, sans LLM ni
réseau.

Sa copie du transcript est mise à jour par les opérations du moteur
(contenu commité et anticipé, troncatures comprises) ; ses segments et
ses actions sont scriptés.
"""

from collections import deque

from jidar.participant.operation import ReplicaOperation, apply_to_core
from jidar.transcript import Participant, TranscriptCore

from ...interface.interruption import Interruption, InterruptionKind
from ...interface.protocol import LlmSegment


class ScriptedSpeculativeParticipant:
    """Participant spéculatif scripté, déterministe : `generate()` renvoie les
    segments du script dans l'ordre, `ask()` les actions du script couvertes
    par le lot.
    """

    def __init__(
        self,
        participant_id: str,
        participants: list[Participant],
        segments: list[tuple[str, bool]] = (),
        actions: list[tuple[int, int, InterruptionKind, dict]] = (),
    ):
        """`segments` : la locution du participant, segment par segment
        `(texte, final)` — chaque `generate()` consomme le suivant.

        `actions` : les actions scriptées, des quadruplets `(index d'événement,
        frontière, espèce, payload)`. Une action est proposée une seule fois,
        par la première demande dont le lot la couvre (frontière dans
        `]start, end]`) : les index visent le transcript courant, et après une
        troncature un index réutilisé désigne un autre événement — re-proposer
        une action la ferait réapparaître à tort. Une action qu'aucune demande ne
        couvre n'est jamais proposée (`remaining_actions`).
        """
        self._participant_id = participant_id
        self._replica = TranscriptCore(participants)
        self._segments = deque(segments)
        self._actions = list(actions)
        self._asks: list[tuple[int, int, int]] = []
        self._proposed: set[int] = set()
        self._received: list[ReplicaOperation] = []
        self._generates = 0

    @property
    def participant_id(self) -> str:
        return self._participant_id

    @property
    def replica(self) -> TranscriptCore:
        """La copie du transcript du participant : contenu commité et anticipé, état perçu."""
        return self._replica

    @property
    def received(self) -> list[ReplicaOperation]:
        """Les opérations reçues, dans l'ordre d'application (trace)."""
        return list(self._received)

    @property
    def generates(self) -> int:
        """Nombre d'appels à `generate` (trace)."""
        return self._generates

    @property
    def asks(self) -> list[tuple[int, int, int]]:
        """Les demandes reçues, dans l'ordre : `(index d'événement, start, end)` (trace)."""
        return list(self._asks)

    @property
    def remaining_actions(self) -> list[tuple[int, int, InterruptionKind, dict]]:
        """Les actions scriptées qu'aucune demande n'a encore couvertes (trace, hors protocole)."""
        return [
            action for index, action in enumerate(self._actions) if index not in self._proposed
        ]

    def apply(self, operation: ReplicaOperation) -> None:
        """Applique une opération à la copie (`apply_to_core`) ; une troncature
        replie l'état anticipé.
        """
        apply_to_core(self._replica, operation)
        self._received.append(operation)

    def generate(self) -> LlmSegment:
        """Le segment scripté suivant ; échoue si le script est épuisé (le moteur a
        demandé plus de segments que prévu).
        """
        if not self._segments:
            raise ValueError(
                "le script de segments est épuisé : plus de segments demandés "
                "que dans le script — chaque prise de parole matérialisée "
                "en consomme un (les reprises incluses)"
            )
        text, final = self._segments.popleft()
        self._generates += 1
        return LlmSegment(text=text, final=final)

    def ask(self, event_index: int, start: int, end: int) -> list[Interruption]:
        """Les actions scriptées de l'événement dont la frontière est dans
        `]start, end]`, non encore proposées, dans l'ordre du script.
        """
        actions = []
        for index, (event, boundary, kind, payload) in enumerate(self._actions):
            if event != event_index or not start < boundary <= end:
                continue
            if index in self._proposed:
                continue
            self._proposed.add(index)
            actions.append(Interruption(boundary=boundary, kind=kind, payload=dict(payload)))
        self._asks.append((event_index, start, end))
        return actions
