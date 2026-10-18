"""Participant LLM scripté (phase 2) : la réalisation déterministe du
protocole de la voie spéculative (A.23) — aucun aléa, aucun appel LLM ni
réseau.

Sa réplique est un cœur de transcript (A.24) mis à jour par les opérations
que le moteur envoie : la voie LLM reçoit le contenu commité **et**
spéculatif, immédiatement à l'ajout (append + troncature, A.23). La
génération (segments, III.1) et les interruptions (actions par
`(événement, frontière)`) sont scriptées. Les méthodes sont synchrones,
comme le protocole : la latence d'un vrai LLM est simulée par le pilote du
moteur, pas par le participant. Le script de segments respecte le contrat
de `LlmSegment` : un segment non fini émet du texte à la naissance d'une
locution (frontière de mot) — le segment vide non fini est refusé par le
moteur (fail-fast, `ValueError`) ; le vide signe la fin de la locution
(`final=True`)."""

from collections import deque

from jidar.participant.operation import ReplicaOperation, apply_to_core
from jidar.transcript import Participant, TranscriptCore

from ...interface.interruption import Interruption, InterruptionKind
from ...interface.protocol import LlmSegment


class ScriptedSpeculativeParticipant:
    """Participant LLM scripté, déterministe (phase 2).

    Sa réplique est un cœur de transcript (A.24) mis à jour par les
    opérations que le moteur envoie : la voie LLM reçoit le contenu
    commité **et** spéculatif, immédiatement à l'ajout (append +
    troncature, A.23). La génération (segments, III.1) et les
    interruptions (actions par `(événement, frontière)`) sont scriptées.
    """

    def __init__(
        self,
        participant_id: str,
        participants: list[Participant],
        segments: list[tuple[str, bool]] = (),
        actions: list[tuple[int, int, InterruptionKind, dict]] = (),
    ):
        """`segments` : la locution du participant, segment par segment
        `(texte, final)` — chaque `generate()` consomme le suivant (III.1) ;
        le script doit en porter autant que de générations du déroulé
        (ouverture, continuation inter-segments, reprise).

        `actions` : les actions interruptives scriptées, des quadruplets
        `(index d'événement, frontière, espèce, payload)` — la frontière b
        est le moment entre le tick b - 1 et le tick b de l'événement
        (ticks numérotés à partir de 0), voir `Interruption`. Une action
        est proposée une seule fois, par la première ask dont le lot la
        couvre (frontière dans `]start, end]`) : les indices visent le
        transcript courant — après une coupure, un index réutilisé est un
        autre événement, et re-proposer une action déjà proposée la
        re-matérialiserait en action fantôme. Une action qu'aucune ask ne
        couvre n'est jamais proposée (`remaining_actions`)."""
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
        """La réplique du participant (A.24) : un cœur de transcript,
        contenu commité et spéculatif, l'état perçu porté par le cœur
        (A.25)."""
        return self._replica

    @property
    def received(self) -> list[ReplicaOperation]:
        """Les opérations reçues, dans l'ordre d'application (trace du
        protocole, A.23)."""
        return list(self._received)

    @property
    def generates(self) -> int:
        """Nombre d'appels `generate` reçus du moteur (trace du
        protocole)."""
        return self._generates

    @property
    def asks(self) -> list[tuple[int, int, int]]:
        """Les questions du moteur (« veux-tu agir ? », A.23), dans
        l'ordre : `(index d'événement, start, end)`. Trace du protocole,
        déterministe."""
        return list(self._asks)

    @property
    def remaining_actions(self) -> list[tuple[int, int, InterruptionKind, dict]]:
        """Les actions scriptées qu'aucune ask n'a encore couvertes (trace
        du script, pour les tests — hors protocole)."""
        return [
            action for index, action in enumerate(self._actions) if index not in self._proposed
        ]

    def apply(self, operation: ReplicaOperation) -> None:
        """Applique une opération de réplique à la réplique (A.24) : le
        moteur transmet les opérations, pas les objets — la réplique
        re-exécute l'opération sur son cœur (mécanisme commun humain/LLM,
        `apply_to_core`) et la troncature replie son état spéculatif
        (III.3, A.25)."""
        apply_to_core(self._replica, operation)
        self._received.append(operation)

    def generate(self) -> LlmSegment:
        """Génère le début ou la suite de la locution (« que veux-tu dire ?
        », A.23) : le segment scripté suivant (III.1), sans aléa.
        Consomme le script ; échoue s'il est épuisé (le moteur ne génère
        que ce que le déroulé a demandé)."""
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
        """« Veux-tu agir ? » (A.23) : renvoie les actions scriptées de
        `event_index` dont la frontière est dans `]start, end]` — elles
        suivent un tick du lot `[start, end[` — proposées une seule fois,
        par la première ask qui les couvre, dans l'ordre du script."""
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
