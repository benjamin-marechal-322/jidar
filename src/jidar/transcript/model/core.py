"""Cœur du transcript (A.24, A.25) : les fonctions d'état des événements
(A.22), le cœur des opérations de données (`TranscriptCore`) et le
contrôle de portée des marqueurs (A.19)."""

from dataclasses import replace
from typing import Any

from .entities import (
    INITIAL_STATE,
    Annotation,
    AnnotationType,
    Document,
    Event,
    EventType,
    GameState,
    Marker,
    Participant,
    ParticipantRole,
)


def _apply_event_state(state: GameState, event: Event) -> GameState:
    """Effets d'état de l'événement lui-même (A.22) : seuls les événements
    d'aparté modifient l'état — une locution ou un silence n'a pas d'effet
    propre (l'axe locution est structurel, porté par le dernier
    événement)."""
    if event.type is EventType.ASIDE_START:
        return replace(state, aside=frozenset(event.payload["participants"]))
    if event.type is EventType.ASIDE_ADD_PARTICIPANT:
        return replace(state, aside=state.aside | {event.payload["participant"]})
    if event.type is EventType.ASIDE_REMOVE_PARTICIPANT:
        return replace(state, aside=state.aside - {event.payload["participant"]})
    if event.type is EventType.ASIDE_END:
        return replace(state, aside=frozenset())
    return state


def _apply_annotation_state(state: GameState, annotation: Annotation) -> GameState:
    """Effets d'état d'une annotation (A.22) : mains (I.7), demandes
    d'aparté (I.7), accès aux documents (I.9)."""
    if annotation.type is AnnotationType.HAND_RAISE:
        return replace(state, hands_raised=state.hands_raised | {annotation.author})
    if annotation.type is AnnotationType.HAND_LOWER:
        return replace(state, hands_raised=state.hands_raised - {annotation.author})
    if annotation.type is AnnotationType.ASIDE_REQUEST:
        return replace(state, aside_requests=state.aside_requests | {annotation.author})
    if annotation.type is AnnotationType.ASIDE_REQUEST_CANCEL:
        return replace(
            state, aside_requests=state.aside_requests - {annotation.author}
        )
    if annotation.type in (AnnotationType.DOCUMENT_GRANT, AnnotationType.DOCUMENT_REVOKE):
        document_id = annotation.payload["document_id"]
        pairs = {
            (document_id, participant)
            for participant in annotation.payload["participants"]
        }
        if annotation.type is AnnotationType.DOCUMENT_GRANT:
            return replace(state, documents=state.documents | pairs)
        return replace(state, documents=state.documents - pairs)
    return state


def _event_tail_state(event: Event) -> GameState:
    """État à la queue de l'événement (A.22) : son état de début, plus
    l'effet de l'événement lui-même, puis ses annotations à l'ordre des
    ticks. Une locution ou un silence n'a pas d'effet propre ; un
    événement instantané ne porte pas d'annotation (A.8) — aucun ordre
    n'est ambigu.
    """
    state = _apply_event_state(event.state, event)
    for annotations in event.annotations.values():
        for annotation in annotations:
            state = _apply_annotation_state(state, annotation)
    return state


def _check_locution_cuts(cuts: tuple[int, ...], text: str) -> None:
    """Invariants structurels des bornes de ticks fermés (A.20) : non
    vides, strictement croissantes, première borne dans le texte (>= 1 —
    chaque coupure est la fin d'un tick : jamais une coupure à 0, ni pour
    une locution ni pour une partie, A.20), et dernière qui ferme le texte.
    Le contenu (bornes == `cut_points` du texte) est la responsabilité de
    la couche (A.17, A.24) : le cœur ne recalcule rien."""
    if not cuts:
        raise ValueError("les coupures d'une locution doivent être non vides")
    if not all(a < b for a, b in zip(cuts, cuts[1:])):
        raise ValueError("les coupures doivent être strictement croissantes")
    if cuts[0] < 1:
        raise ValueError("la première coupure doit être dans le texte")
    if cuts[-1] != len(text):
        raise ValueError("la coupure finale doit fermer le texte (A.20)")


class TranscriptCore:
    """Cœur du transcript (A.24) : la structure et les opérations
    d'ajout/suppression, portées par le transcript moteur (`Transcript`)
    et par les répliques des participants.

    La structure : le répertoire des participants, les slots denses des
    événements — un slot par événement, **la position est l'index du
    transcript** —, les documents. Le
    transcript moteur porte tous ses
    événements ; la réplique d'un participant ne porte que ceux que le
    moteur lui diffuse, un slot SKIP par événement non porté
    (`skip_event`) : durée 0, aucune donnée de l'événement non porté,
    l'état perçu du préfixe snapshoté à l'insertion (A.25).

    Les opérations de données : ajout en queue (`add_event`,
    `add_locution`, `add_silence`, `add_annotation`, `add_document`),
    extension du dernier événement (`extend_locution`, `extend_silence`),
    troncature (`delete_after`), réservation d'un slot SKIP
    (`skip_event`). Les opérations de locution reçoivent le contenu
    canonique — le texte normalisé et les bornes des ticks fermés
    (A.17, A.20) : la normalisation et le découpage en ticks sont la
    couche qui reçoit le texte brut (le moteur), le cœur ne recalcule
    rien (la réplique re-exécute l'opération telle quelle, A.24). La
    discipline de pile (A.17) est structurelle : toute
    mutation ne touche que le dernier événement, ou tronque le dernier
    événement gardé et supprime la suite ; le préfixe gardé est invariant.

    Le cœur ne porte **ni présent, ni validation** : le présent partagé
    (`commit_to`, A.14), la validation des actions contre l'état (A.22)
    et la monotonie du commit (A.19) sont la couche moteur (`Transcript`).
    Le cœur porte **l'état de ses événements** (A.25) : l'état courant
    (`state`) est le repli O(1) des événements portés — sur le transcript
    moteur c'est l'état du monde (A.22), sur la réplique c'est l'état
    perçu par le participant (la part diffusée) ; chaque événement
    snapshot cet état à son insertion. La réplique ne porte pas non plus
    d'identification de participant ni de logique de visibilité : le
    moteur filtre avant d'appeler les participants (A.23, A.24).
    """

    def __init__(self, participants: list[Participant]):
        self._participants: dict[str, Participant] = {p.id: p for p in participants}
        self._events: list[Event] = []
        self._documents: dict[str, Document] = {}
        self._state: GameState = INITIAL_STATE

    @property
    def participants(self) -> dict[str, Participant]:
        return dict(self._participants)

    def participant(self, participant_id: str) -> Participant:
        return self._participants[participant_id]

    def game_master(self) -> Participant:
        for participant in self._participants.values():
            if participant.role is ParticipantRole.GAME_MASTER:
                return participant
        raise LookupError("aucun MJ déclaré")

    @property
    def all_participant_ids(self) -> frozenset[str]:
        return frozenset(self._participants)

    @property
    def events(self) -> list[Event]:
        return list(self._events)

    def event(self, event_index: int) -> Event:
        return self._events[event_index]

    @property
    def state(self) -> GameState:
        """État du jeu courant porté par le cœur — l'état de ses
        événements (A.25) : après le dernier événement porté et ses
        annotations. `INITIAL_STATE` si le cœur ne porte aucun
        événement."""
        return self._state

    def state_at(self, marker: Marker) -> GameState:
        """L'état du monde au marqueur (A.22, A.25) : l'état du préfixe
        jusqu'au marqueur — les événements complets avant le marqueur
        (effet de l'événement + annotations, à l'ordre des ticks) et les
        annotations des ticks strictement antérieurs au marqueur sur
        l'événement qui le contient. Le domaine de marqueur est celui du
        reste de l'API (`commit_to`, `delete_after`) : l'index dans
        `[-1, len)` — le marqueur pointe dans le contenu ; la fin du
        contenu s'exprime sur la face arrière `(i, durée)`, jamais en
        `(len, 0)` (l'« état après tout » est la propriété `state`).
        Les états de bord : `(-1, 0)` et `(0, 0)` → `INITIAL_STATE` (le
        départ), `(i, 0)` → l'état de tête de l'événement (`event.state`,
        A.25), `(i, durée)` → la queue de l'événement (son effet + ses
        annotations).

        La base de la pré-validation du moteur (A.25 §3) : l'action LLM
        se joue au point de coupure (l'état du point, pas l'état de
        queue — la spéculation après le point ne la concerne pas),
        l'action humaine se joue au présent (l'état du préfixe commité).
        Le transcript re-valide à l'effet, sur l'état replié par la
        coupure : la pré-validation et la re-validation coïncident.

        Le slot SKIP est total sur sa frontière : `Marker(i, 0)` sur un
        slot renvoie l'état perçu du préfixe — l'état de tête du slot,
        son snapshot `state` (A.25). `Marker(i, t > 0)` sur un slot lève
        `ValueError` : l'espace de marqueurs d'un slot est la frontière
        uniquement — sa durée est 0, pas de tick fantôme (A.19).
        """
        i, t = marker.event_index, marker.boundary
        if i < -1 or (i == -1 and t != 0):
            raise ValueError("marqueur hors du transcript")
        if i < 0:
            return INITIAL_STATE
        if i == 0 and t == 0:
            return INITIAL_STATE
        if i >= len(self._events):
            raise ValueError("marqueur hors du transcript")
        event = self._events[i]
        if t == 0:
            return event.state
        if t > event.duration_ticks:
            raise ValueError("marqueur au-delà du contenu de l'événement")
        if t == event.duration_ticks:
            return _event_tail_state(event)
        state = event.state
        for tick in range(t):
            for annotation in event.annotations.get(tick, []):
                state = _apply_annotation_state(state, annotation)
        return state

    def __len__(self) -> int:
        return len(self._events)

    def event_tick_count(self, event: Event) -> int:
        """Nombre de ticks occupés par un événement : sa durée stockée
        (A.19) — locution : nombre de ticks, silence : durée accumulée,
        autres types : un tick (exception documentée (A.19, A.24) : le
        slot SKIP de la réplique porte une durée de 0). O(1)."""
        return event.duration_ticks

    def absolute_tick(self, event_index: int) -> int:
        """Tick absolu au début d'un événement : stocké à l'insertion,
        invariant par la discipline de pile (A.19). Sur la réplique, la
        ligne de temps est celle de la réplique — la somme des durées des
        événements portés (A.24). O(1)."""
        return self._events[event_index].start_tick

    def _resolve_visibility(self, visibility: frozenset[str] | None) -> frozenset[str]:
        return self.all_participant_ids if visibility is None else visibility

    def _next_start_tick(self) -> int:
        """Tick absolu du début du prochain événement ajouté (A.19) : la
        somme des durées des événements portés avant lui — 0 si le cœur est
        vide. Le slot SKIP (événement non porté, A.24) porte une durée de 0
        : sur la réplique, la ligne de temps est celle de la réplique."""
        if not self._events:
            return 0
        return self._events[-1].start_tick + self._events[-1].duration_ticks

    def add_event(
        self,
        type: EventType,
        *,
        visibility: frozenset[str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Event:
        """Ajoute un événement principal instantané (apartés) à données
        plates.

        Les locutions passent par `add_locution`, qui ajoute la
        normalisation et le calcul des points de coupure. Les silences
        passent par `add_silence` (durée initiale strictement positive,
        A.19) : un événement sans durée est inexprimable. L'état du jeu au
        début de l'événement est snapshot depuis l'état du cœur (A.25) ;
        la validation de l'état (I.8, A.22) est un point de la couche
        moteur.
        """
        if type is EventType.SILENCE:
            raise ValueError(
                "les silences passent par add_silence (durée initiale strictement positive)"
            )
        event = Event(
            type=type,
            visibility=self._resolve_visibility(visibility),
            start_tick=self._next_start_tick(),
            duration_ticks=1,
            payload=dict(payload or {}),
            state=self._state,
        )
        self._events.append(event)
        self._state = _apply_event_state(self._state, event)
        return event

    def add_locution(
        self,
        speaker: str,
        text: str,
        cuts: tuple[int, ...],
        *,
        visibility: frozenset[str] | None = None,
    ) -> Event:
        """Ajoute une locution : le texte normalisé et les bornes des
        ticks fermés (A.20) — les points de coupure de la famille
        complète plus la fin du texte — avant insertion. Le contenu
        canonique est la responsabilité de la couche qui reçoit le texte
        brut (le moteur, A.17, A.24) : le cœur ne normalise ni ne recalcule
        les coupures — la réplique re-exécute l'opération telle quelle.
        Invariants structurels contrôlés ici : texte non vide, bornes non
        vides, strictement croissantes, première borne dans le texte,
        dernière qui ferme le texte (A.20). Le texte peut être partiel :
        l'événement se prolonge par `extend_locution` tant qu'il est le
        dernier événement du cœur (production incrémentale,
        A.12/A.14/A.17).

        Le locuteur est validé par la couche qui le porte (le moteur,
        A.24) ; l'état au début de l'événement est snapshot depuis l'état
        du cœur (A.25)."""
        if not text:
            raise ValueError("le texte doit être non vide")
        _check_locution_cuts(cuts, text)
        event = Event(
            type=EventType.LOCUTION,
            visibility=self._resolve_visibility(visibility),
            start_tick=self._next_start_tick(),
            duration_ticks=len(cuts),
            speaker=speaker,
            text=text,
            cuts=cuts,
            state=self._state,
        )
        self._events.append(event)
        self._state = _apply_event_state(self._state, event)
        return event

    def extend_locution(self, text: str, cuts: tuple[int, ...]) -> None:
        """Prolonge la dernière locution en cours de production
        incrémentale (A.12, A.17).

        Pas d'index d'événement : l'opération porte structurellement sur le
        dernier événement du cœur — opérer sur un événement non dernier est
        inexprimable (le moteur supprime d'abord le contenu qui suit,
        `delete_after`). La partie est du contenu canonique — un texte
        normalisé et ses bornes de coupures (A.17, A.20) : la normalisation
        et le découpage sont la responsabilité de la couche qui reçoit le
        texte brut (le moteur, A.24) — le cœur ne recalcule rien. Le
        contrat de frontière de mot (le chunk brut commence par un espace,
        A.17 §2) porte sur le texte brut et vit dans la couche moteur
        (`Transcript.extend_locution`) : le cœur accepte toute partie
        canonique, y compris une partie intra-mot — la diffusion tick par
        tick à la voie réactive prolonge la réplique d'un tick à la fois
        (`B|`, puis `onj|`, …). L'extension ne touche que la partie : les coupures de
        la base sont invariantes, la coupure finale de l'ancienne base
        (A.20) devient une coupure interne, et les coupures de la partie
        — strictement positives dans son espace de tête : sa borne de tête
        n'est pas une coupure de la partie, c'est la coupure finale de la
        base qui la couvre (convention des bornes, A.20) — sont ajoutées
        décalées de la longueur de la base. Un texte tronqué ne finit
        jamais par un espace (aucun tick n'est un espace seul, A.18) :
        pas de cas de couture particulier.
        """
        if not self._events:
            raise ValueError("le transcript est vide")
        if not text:
            raise ValueError("le texte doit être non vide")
        event = self._events[-1]
        if event.type is not EventType.LOCUTION:
            raise ValueError("l'événement n'est pas une locution")
        _check_locution_cuts(cuts, text)
        end = len(event.text)
        # la coupure finale existante (à `end`, A.20) couvre le point de
        # couture : la borne de tête de la partie n'est pas une coupure de
        # la partie — les coupures de la partie, strictement positives dans
        # son espace de tête, sont ajoutées décalées, puis la nouvelle
        # coupure finale ferme le nouveau dernier tick.
        event.cuts = event.cuts + tuple(end + p for p in cuts)
        event.text = event.text + text
        event.duration_ticks = len(event.cuts)

    def add_silence(
        self,
        ticks: int,
        *,
        visibility: frozenset[str] | None = None,
    ) -> Event:
        """Ajoute un silence de durée initiale `ticks`, strictement positive
        (A.19) : la durée est le contenu de l'événement, comme le texte
        d'une locution — pas de silence sans durée, pas de « silence
        ouvert ». Elle s'accumule par `extend_silence` tant que
        l'événement est le dernier du cœur, figée ensuite
        (A.13/A.14/A.17). L'état au début de l'événement est snapshot
        depuis l'état du cœur (A.25)."""
        if ticks <= 0:
            raise ValueError("la durée initiale d'un silence doit être strictement positive")
        event = Event(
            type=EventType.SILENCE,
            visibility=self._resolve_visibility(visibility),
            start_tick=self._next_start_tick(),
            duration_ticks=ticks,
            state=self._state,
        )
        self._events.append(event)
        self._state = _apply_event_state(self._state, event)
        return event

    def extend_silence(self, ticks: int) -> None:
        """Accumule des ticks dans le dernier silence (A.13, A.17, A.19).

        La durée du silence — son contenu — s'accumule au fil du présent,
        comme le texte d'une locution (A.12) ; elle est strictement
        positive dès la création (A.19). Pas d'index d'événement :
        l'opération porte structurellement sur le dernier événement du
        cœur — opérer sur un événement non dernier est inexprimable (le
        moteur supprime d'abord le contenu qui suit, `delete_after`).
        """
        if not self._events:
            raise ValueError("le transcript est vide")
        if ticks <= 0:
            raise ValueError("l'incrément de durée doit être strictement positif")
        event = self._events[-1]
        if event.type is not EventType.SILENCE:
            raise ValueError("l'événement n'est pas un silence")
        event.duration_ticks += ticks

    def skip_event(self) -> None:
        """Réserve le slot d'un événement que le cœur ne porte pas
        (événement non porté de la réplique, A.24) : un événement
        `EventType.SKIP` — durée 0 (le slot n'est pas un contenu de partie,
        il n'entre pas dans la ligne de temps de la réplique, somme des
        durées portées), pas de speaker, de texte, de coupures ni de
        payload, visibilité vide — et l'état perçu du préfixe snapshoté
        depuis l'état du cœur (A.25) : même mécanisme que les événements
        portés. La réplique reste dense — la position est l'index du
        transcript, le marqueur de troncature du transcript (III.2)
        s'applique tel quel. Le transcript moteur ne contient jamais de
        SKIP : l'opération est celle du cœur, non exposée par la couche
        moteur."""
        self._events.append(
            Event(
                type=EventType.SKIP,
                visibility=frozenset(),
                start_tick=self._next_start_tick(),
                duration_ticks=0,
                state=self._state,
            )
        )

    def add_annotation(
        self,
        type: AnnotationType,
        author: str,
        visibility: frozenset[str],
        content: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Annotation:
        """Rattache une annotation au dernier événement du cœur, sur son
        dernier tick (I.2, A.17).

        La position est dérivée du dernier tick — l'index k (0-based) du
        tick que l'annotation ferme, posé à sa borne droite `cuts[k]`
        (locution, A.20) ou à `duration_ticks - 1` (silence, durée
        strictement positive, A.19) : la clé de la map `annotations`.
        La validation de l'état (I.7, I.9, A.22), le contrôle de la
        visibilité et la référence de document sont des points de la couche
        moteur ; l'attachement et l'effet d'état (A.25) sont la donnée.
        """
        if not self._events:
            raise ValueError("le transcript est vide")
        event = self._events[-1]
        if event.type not in (EventType.LOCUTION, EventType.SILENCE):
            raise ValueError("une annotation ne se rattache qu'à une locution ou à un silence")
        position = event.duration_ticks - 1
        annotation = Annotation(
            type=type,
            author=author,
            visibility=visibility,
            content=content,
            payload=dict(payload or {}),
        )
        event.annotations.setdefault(position, []).append(annotation)
        self._state = _apply_annotation_state(self._state, annotation)
        return annotation

    def delete_after(self, marker: Marker) -> None:
        """Supprime tout ce qui suit le marqueur (A.14) — la troncature à la
        queue : l'événement contenant le marqueur est tronqué à son tick
        (texte, coupures, annotations, durée du silence) ou supprimé si le
        marqueur est à son début, et les événements suivants sont
        supprimés. La discipline de pile (A.17) : le préfixe gardé est
        invariant.

        Le marqueur est celui du transcript (III.2) : il s'applique tel
        quel à la réplique (A.24) — un marqueur au-delà de la queue du cœur
        le laisse inchangé (le cœur est entièrement avant la coupure), un
        marqueur sur un slot SKIP tronque la suite sans toucher au slot
        (aucun contenu à tronquer : le slot est gardé si le marqueur n'est
        pas à sa tête).
        Les bornes absolues sont contrôlées avant le no-op de queue : un
        marqueur mal formé au-delà de la queue est toujours refusé.
        """
        if marker.boundary < 0 or marker.event_index < -1:
            raise ValueError("marqueur hors du transcript")
        if marker.event_index == -1 and marker.boundary != 0:
            raise ValueError("marqueur hors du transcript")
        if marker.event_index >= len(self._events):
            return
        _validate_marker(marker, self)
        index, tick = marker.event_index, marker.boundary
        kept_from = 0 if index == -1 else index
        if index >= 0:
            if tick > 0:
                self._truncate_event_to_tick(index, tick)
                kept_from = index + 1
        self._events = self._events[:kept_from]
        # l'état est replié une fois, depuis le dernier slot gardé
        # (annotations déjà filtrées par la troncature) — un slot SKIP à la
        # queue porte l'état perçu du préfixe (A.24, A.25).
        if self._events:
            self._state = _event_tail_state(self._events[-1])
        else:
            self._state = INITIAL_STATE

    def _truncate_event_to_tick(self, event_index: int, tick: int) -> None:
        """Tronque un événement au tick donné : texte et coupures d'une
        locution (A.17), durée d'un silence. Les annotations du tick coupé
        et au-delà sont jetées : une annotation est conservée si et seulement
        si son tick k est strictement inférieur au nombre de ticks gardés.
        La durée gardée reste strictement positive (tick 0 supprime
        l'événement entier, A.19). Un slot SKIP n'a aucun contenu à
        tronquer : no-op explicite (la borne de tick du marqueur est sautée
        pour les slots SKIP, `_validate_marker`)."""
        event = self._events[event_index]
        if event.type is EventType.SKIP:
            return
        if event.type is EventType.LOCUTION:
            # tick 1..duration (tick 0 supprime l'événement) ; la borne du
            # tick `tick` est `cuts[tick-1]` (A.20).
            event.text = event.text[: event.cuts[tick - 1]]
            event.cuts = event.cuts[:tick]
            event.duration_ticks = tick
        elif event.type is EventType.SILENCE:
            event.duration_ticks = tick
        event.annotations = {k: v for k, v in event.annotations.items() if k < tick}

    def add_document(self, document: Document) -> None:
        self._documents[document.id] = document

    @property
    def documents(self) -> dict[str, Document]:
        return dict(self._documents)

    def document(self, document_id: str) -> Document:
        return self._documents[document_id]


def _validate_marker(marker: Marker, core: TranscriptCore) -> None:
    """Contrôle de portée d'un marqueur (A.19) : l'index dans
    `[-1, len)`, le tick dans la durée de l'événement — sauf pour les slots
    SKIP (durée 0) : le marqueur du transcript, valide sur le transcript
    moteur, s'applique à la réplique tel quel (III.2, A.24) — le slot SKIP
    n'a aucun contenu à tronquer, la borne de tick est sautée."""
    if marker.boundary < 0 or marker.event_index < -1 or marker.event_index >= len(core):
        raise ValueError("marqueur hors du transcript")
    if marker.event_index == -1 and marker.boundary != 0:
        raise ValueError("marqueur hors du transcript")
    if marker.event_index >= 0:
        event = core.event(marker.event_index)
        if event.type is not EventType.SKIP and marker.boundary > event.duration_ticks:
            raise ValueError("marqueur au-delà du contenu de l'événement")

