"""Participant LLM scripté (phase 2) : la réalisation déterministe du
protocole de la voie spéculative (A.23) — aucun aléa, aucun appel LLM ni
réseau, la latence asynchrone se simule par un retard de réponse.

Sa réplique est un cœur de transcript (A.24) mis à jour par les opérations
que le moteur envoie : la voie LLM reçoit le contenu commité **et**
spéculatif, immédiatement à l'ajout (append + troncature, A.23). La
génération (segments, III.1) et les interruptions (actions par
`(événement, tick)`) sont scriptées — la phase 2 n'effectue ni appel LLM
ni accès réseau ; le vrai LLM (phase 4a) branchera la même interface avec
sa propre latence asynchrone. Le script de segments respecte le contrat de
`LlmSegment` : un segment non fini émet du texte à la naissance d'une
locution (frontière de mot) — le segment vide non fini est refusé par le
moteur (fail-fast, `ValueError`) ; le vide signe la fin de la locution
(`final=True`)."""

from collections import deque

from jidar.participant.operation import ReplicaOperation, apply_to_core
from jidar.transcript import Participant, TranscriptCore

from ...interface.interruption import Interruption, InterruptionKind, LlmResponse
from ...interface.protocol import LlmSegment


class ScriptedSpeculativeParticipant:
    """Participant LLM scripté, déterministe (phase 2).

    Sa réplique est un cœur de transcript (A.24) mis à jour par les
    opérations que le moteur envoie : la voie LLM reçoit le contenu
    commité **et** spéculatif, immédiatement à l'ajout (append +
    troncature, A.23). La génération (segments, III.1) et les
    interruptions (actions par `(événement, tick)`) sont scriptées — la
    phase 2 n'effectue ni appel LLM ni accès réseau ; le vrai LLM (phase
    4a) branchera la même interface avec sa propre latence asynchrone.
    Le script de segments respecte le contrat de `LlmSegment` : un
    segment non fini émet du texte à la naissance d'une locution
    (frontière de mot) — le segment vide non fini est refusé par le
    moteur (fail-fast, `ValueError`) ; le vide signe la fin de la
    locution (`final=True`).
    """

    def __init__(
        self,
        participant_id: str,
        participants: list[Participant],
        segments: list[tuple[str, bool]] = (),
        actions: list[tuple[int, int, InterruptionKind, dict]] = (),
        delay_responses: int = 0,
    ):
        """`segments` : la locution du participant, segment par segment
        `(texte, final)` — chaque `generate()` consomme le suivant (III.1) ;
        par la première génération (ouverture, continuation inter-
        segments, reprise — le script doit en porter autant que de
        générations du déroulé). `actions` : les actions interruptives
        scriptées, une quadruple `(index d'événement, tick local, espèce,
        payload)` — une action est proposée une seule fois, par la
        première ask qui couvre son tick (les indices visent le transcript
        courant : après une coupure, un index réutilisé est un autre
        événement — une action proposée n'est jamais re-proposée). Une
        action dont le tick n'est couvert par aucune ask — son événement
        est tronqué ou supprimé avant, ou le participant est gelé quand
        le moteur l'interroge (contenu d'un aparté réservé aux membres) —
        n'est jamais proposée : elle reste dans `remaining_actions` et
        bloque la fin de session (`EngineCore.session_over`) : chaque
        action du script doit être couvrable par une ask (son tick doit
        exister dans un événement que le participant porte, et le moteur
        doit l'interroger sur cet intervalle alors qu'il n'est pas
        gelé).
        `delay_responses` : nombre de polls avant que la réponse d'un ask
        soit disponible (simulation de la latence asynchrone, A.23)."""
        self._participant_id = participant_id
        self._replica = TranscriptCore(participants)
        self._segments = deque(segments)
        self._actions = list(actions)
        self._delay = delay_responses
        self._queue: deque[tuple[int, LlmResponse]] = deque()
        self._asks: list[tuple[int, int, int, int]] = []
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
    def asks(self) -> list[tuple[int, int, int, int]]:
        """Les questions du moteur (« veux-tu agir ? », A.23), dans
        l'ordre : `(index d'événement, start, end, version)`.
        Trace du protocole, déterministe."""
        return list(self._asks)

    @property
    def remaining_actions(self) -> list[tuple[int, int, InterruptionKind, dict]]:
        """Les actions scriptées encore jamais couvertes par un ask — la
        fin de session de l'adaptateur temps réel (les actions déjà
        proposées n'engagent plus rien : leur lot a été interrogé). Une
        action jamais couvrable par une ask (tick hors du contenu que le
        participant porte, ou participant gelé quand le moteur
        l'interroge) reste ici indéfiniment et bloque la fin de
        session."""
        return [action for index, action in enumerate(self._actions) if index not in self._proposed]

    @property
    def pending(self) -> bool:
        """Une réponse d'ask est en attente de collecte (latence simulée,
        A.23)."""
        return bool(self._queue)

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
        que ce que le déroulé a demandé : un segment par génération —
        ouverture de locution, continuation inter-segments (III.1),
        reprise de flux ; le script doit en porter autant que de
        générations du déroulé)."""
        if not self._segments:
            raise ValueError(
                "le script de segments est épuisé : plus de segments demandés "
                "que dans le script — chaque prise de parole matérialisée "
                "en consomme un (les reprises incluses)"
            )
        text, final = self._segments.popleft()
        self._generates += 1
        return LlmSegment(text=text, final=final)

    def ask(self, event_index: int, start: int, end: int, version: int) -> None:
        """« Veux-tu agir ? » (A.23) : les actions scriptées de
        `event_index` dont le tick est dans l'intervalle [start, end[
        (ticks locaux de l'événement) — proposées une seule fois, par la
        première ask qui couvre leur tick (trait du scripté : le vrai LLM
        répond à chaque ask, mais les indices des actions visent le
        transcript courant — après une coupure, un index réutilisé est un
        autre événement, et re-proposer une action déjà proposée la
        re-matérialiserait en action fantôme). La réponse est asynchrone —
        elle est marquée de la version du transcript au moment de la
        question et collectée par `poll_responses` ; le moteur la rejette
        si le transcript a changé depuis (réponse obsolète, A.23)."""
        actions = []
        for index, (event, tick, kind, payload) in enumerate(self._actions):
            if event != event_index or not start <= tick < end:
                continue
            if index in self._proposed:
                continue
            self._proposed.add(index)
            actions.append(Interruption(tick=tick, kind=kind, payload=dict(payload)))
        response = LlmResponse(
            version=version, event_index=event_index, actions=tuple(actions)
        )
        self._asks.append((event_index, start, end, version))
        self._queue.append((self._delay, response))

    def poll_responses(self) -> list[LlmResponse]:
        """Collecte les réponses prêtes (A.23) : chaque ask met
        `delay_responses` polls à devenir disponible — la simulation de la
        réponse calculée dans un thread séparé."""
        ready = [response for wait, response in self._queue if wait <= 0]
        self._queue = deque(
            (wait - 1, response) for wait, response in self._queue if wait > 0
        )
        return ready
