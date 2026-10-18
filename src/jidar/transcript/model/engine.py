"""Couche moteur du transcript (A.24) : le présent partagé (A.14), la
validation des actions (A.22) et le filtrage moteur `projects_to`
(A.23)."""

from typing import Any

from ..cut_points import cut_points
from ..normalization import NumberConverter, normalize, normalize_chunk
from .core import TranscriptCore, _validate_marker
from .entities import (
    REVEAL_EVENT_AND_PARTICIPANTS,
    REVEAL_EVENT_ONLY,
    REVEAL_NONE,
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


class Transcript:
    """Le transcript de la partie (I.2) : la séquence d'événements du monde
    partagé, et la couche moteur qui le fait vivre (A.24).

    Une seule séquence porte le passé (avant le présent), l'événement en
    cours (tranché au présent) et le futur anticipé (au-delà du présent) —
    A.14. Le présent partagé (`present`) est la frontière : le préfixe
    commité est immuable et alimente les répliques ; la zone spéculative
    est extensible (`extend_locution`, `extend_silence`) et supprimable
    (`delete_after`). Le présent avance par `commit_to` (monotone au sens
    de l'ordre lexicographique des marqueurs, A.19). Chaque événement porte
    son tick absolu de début (`start_tick`) et sa durée (`duration_ticks`,
    strictement positive), tous deux stockés à l'insertion et invariants par
    la discipline de pile (A.17/A.19). Le transcript porte l'état du jeu
    courant (`state`, A.22, A.25) — le repli de ses événements, porté par
    le cœur : chaque événement snapshot l'état à son début, et la
    validation des actions (A.22) s'exerce sur l'état courant.

    La structure, les opérations de données et l'état porté par les
    événements (A.25) sont le **cœur** (`TranscriptCore`, A.24) : la
    couche moteur y ajoute le présent partagé et les validations — la
    validation des actions contre l'état (A.22), la monotonie du commit
    (A.19), le refus de supprimer du contenu commité (`delete_after`).
    Les répliques des participants sont des instances pures du cœur.
    Le transcript moteur ne contient jamais de slot SKIP : `skip_event`
    est une opération du cœur, réservée aux répliques (A.24) — la couche
    moteur n'y expose pas l'opération.
    """

    def __init__(
        self,
        participants: list[Participant],
        number_converter: NumberConverter | None = None,
    ):
        ids = [p.id for p in participants]
        if len(ids) != len(set(ids)):
            raise ValueError("identifiants de participants en double")
        game_masters = [p for p in participants if p.role is ParticipantRole.GAME_MASTER]
        if len(game_masters) != 1:
            raise ValueError("chaque partie possède exactement un MJ")
        self._number_converter = number_converter
        self._core = TranscriptCore(participants)
        self._present: Marker = Marker(event_index=-1, boundary=0)

    @property
    def present(self) -> Marker:
        """Le présent partagé : frontière entre le passé commité et le futur
        anticipé (A.14). Effet interne du transcript (A.23) : il décide ce
        que le moteur diffuse aux répliques."""
        return self._present

    @property
    def state(self) -> GameState:
        """État du jeu courant — après le dernier événement et ses
        annotations (A.22) : l'état auquel la prochaine action s'exerce.
        Porté par le cœur (A.25) — l'état du monde : le transcript moteur
        porte tous ses événements. `INITIAL_STATE` s'il est vide."""
        return self._core.state

    def state_at(self, marker: Marker) -> GameState:
        """L'état du monde au marqueur (A.22, A.25) : l'état du préfixe
        jusqu'au marqueur — la base de la pré-validation du moteur
        (A.25 §3). Voir `TranscriptCore.state_at`."""
        return self._core.state_at(marker)

    @property
    def participants(self) -> dict[str, Participant]:
        return self._core.participants

    def participant(self, participant_id: str) -> Participant:
        return self._core.participant(participant_id)

    def game_master(self) -> Participant:
        return self._core.game_master()

    @property
    def all_participant_ids(self) -> frozenset[str]:
        return self._core.all_participant_ids

    @property
    def events(self) -> list[Event]:
        return self._core.events

    def event(self, event_index: int) -> Event:
        return self._core.event(event_index)

    def __len__(self) -> int:
        return len(self._core)

    def event_tick_count(self, event: Event) -> int:
        """Nombre de ticks occupés par un événement : sa durée stockée
        (A.19) — locution : nombre de ticks, silence : durée accumulée,
        autres types : un tick. O(1)."""
        return self._core.event_tick_count(event)

    def absolute_tick(self, event_index: int) -> int:
        """Tick absolu au début d'un événement : stocké à l'insertion,
        invariant par la discipline de pile (A.19) — utile au moteur pour le
        positionnement, le rejouement et le debug. O(1)."""
        return self._core.absolute_tick(event_index)

    def projects_to(self, event: Event, participant_id: str) -> bool:
        """Filtrage moteur (A.23, A.24) : la réplique de `participant_id`
        porte-t-elle l'événement — l'événement visible, ou l'`ASIDE_END`
        invisible à révélation non nulle (le marqueur de révélation est
        porté par toutes les répliques, I.8) ? Sinon le moteur réserve un
        slot SKIP sur la réplique (`skip_event`)."""
        if participant_id in event.visibility:
            return True
        if event.type is EventType.ASIDE_END:
            return event.payload.get("reveal_level", REVEAL_NONE) in (
                REVEAL_EVENT_ONLY,
                REVEAL_EVENT_AND_PARTICIPANTS,
            )
        return False

    def _validate_aside_start(self, payload: dict[str, Any]) -> None:
        """Contrôles d'un `ASIDE_START` (I.8, A.22) : pas d'aparté en cours
        (les apartés ne s'imbriquent pas), payload `participants` non vide,
        sans doublon, connu et incluant le MJ — le pilote fait partie de
        l'aparté qu'il déclenche."""
        if self.state.aside:
            raise ValueError(
                "un aparté est déjà en cours (les apartés ne s'imbriquent pas)"
            )
        participants = payload.get("participants")
        if not participants:
            raise ValueError("participants manquants dans le payload de l'aparté")
        if len(participants) != len(set(participants)):
            raise ValueError("participants dupliqués dans le payload de l'aparté")
        for participant_id in participants:
            if participant_id not in self.participants:
                raise ValueError(f"participant inconnu : {participant_id}")
        if self.game_master().id not in participants:
            raise ValueError("le MJ doit faire partie de l'aparté qu'il déclenche")

    def _validate_aside_member(
        self, payload: dict[str, Any], adding: bool
    ) -> None:
        """Contrôles d'un `ASIDE_ADD_PARTICIPANT` ou
        `ASIDE_REMOVE_PARTICIPANT` (I.8, A.22) : aparté en cours, payload
        `participant` connu — non membre à l'ajout, membre au retrait (et
        non le MJ : il ne peut pas se retirer de l'aparté qu'il pilote)."""
        if not self.state.aside:
            raise ValueError("aucun aparté en cours")
        participant_id = payload.get("participant")
        if not participant_id:
            raise ValueError("participant manquant dans le payload de l'aparté")
        if participant_id not in self.participants:
            raise ValueError(f"participant inconnu : {participant_id}")
        in_aside = participant_id in self.state.aside
        if adding == in_aside:
            message = (
                "le participant est déjà dans l'aparté"
                if adding
                else "le participant n'est pas dans l'aparté"
            )
            raise ValueError(message)
        if not adding and participant_id == self.game_master().id:
            raise ValueError("le MJ ne peut pas se retirer de l'aparté qu'il pilote")

    def _validate_annotation_state(
        self, type: AnnotationType, author: str, payload: dict[str, Any]
    ) -> None:
        """Contrôles d'état d'une annotation (I.7, I.9, A.22) : une action
        contradictoire avec l'état courant est refusée — jamais lever une
        main déjà levée ni baisser une main baissée ; une demande d'aparté
        est joueur uniquement, sans demande en attente en double, et son
        annulation suppose une demande en attente ; un octroi de document ne
        se fait pas en double, une révocation suppose l'accès (les
        destinataires sont présents, non vides et connus). L'arbitrage des
        actions concurrentes (I.6) reste un point du moteur."""
        state = self.state
        if type is AnnotationType.HAND_RAISE:
            if author in state.hands_raised:
                raise ValueError("la main est déjà levée")
        elif type is AnnotationType.HAND_LOWER:
            if author not in state.hands_raised:
                raise ValueError("la main est déjà baissée")
        elif type is AnnotationType.ASIDE_REQUEST:
            if self.participant(author).role is not ParticipantRole.PLAYER:
                raise ValueError("la demande d'aparté est réservée aux joueurs")
            if author in state.aside_requests:
                raise ValueError("une demande d'aparté est déjà en attente")
        elif type is AnnotationType.ASIDE_REQUEST_CANCEL:
            if author not in state.aside_requests:
                raise ValueError("aucune demande d'aparté en attente")
        elif type in (AnnotationType.DOCUMENT_GRANT, AnnotationType.DOCUMENT_REVOKE):
            participants = payload.get("participants")
            if not participants:
                raise ValueError(
                    "participants manquants dans le payload du document"
                )
            for participant_id in participants:
                if participant_id not in self.participants:
                    raise ValueError(f"participant inconnu : {participant_id}")
            pairs = {
                (payload["document_id"], participant_id)
                for participant_id in participants
            }
            if type is AnnotationType.DOCUMENT_GRANT and pairs & state.documents:
                raise ValueError("le document est déjà remis à ce participant")
            if type is AnnotationType.DOCUMENT_REVOKE and not pairs <= state.documents:
                raise ValueError("le document n'est pas remis à ce participant")

    def add_event(
        self,
        type: EventType,
        *,
        visibility: frozenset[str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Event:
        """Ajoute un événement principal à données plates (apartés).

        Les locutions passent par `add_locution`, qui ajoute la validation du
        locuteur, la normalisation et le calcul des points de coupure. Les
        silences passent par `add_silence` (durée initiale strictement
        positive, A.19) : un silence sans durée est inexprimable.

        Valide l'état (I.8, A.22) : un `ASIDE_START` suppose qu'aucun aparté
        n'est en cours (les apartés ne s'imbriquent pas) et un payload
        `participants` non vide, sans doublon, connu et incluant le MJ ; un
        ajout ou un retrait suppose un aparté en cours et un payload
        `participant` connu — non membre à l'ajout, membre au retrait (et
        non le MJ : il ne peut pas se retirer de l'aparté qu'il pilote) ; un
        `ASIDE_END` suppose un aparté en cours. Le cœur effectue l'ajout
        et snapshot l'état courant (A.25).
        """
        payload = dict(payload or {})
        if type is EventType.ASIDE_START:
            self._validate_aside_start(payload)
        elif type is EventType.ASIDE_ADD_PARTICIPANT:
            self._validate_aside_member(payload, adding=True)
        elif type is EventType.ASIDE_REMOVE_PARTICIPANT:
            self._validate_aside_member(payload, adding=False)
        elif type is EventType.ASIDE_END:
            if not self.state.aside:
                raise ValueError("aucun aparté en cours")
        return self._core.add_event(
            type, visibility=visibility, payload=payload
        )

    def add_locution(
        self,
        speaker: str,
        raw_text: str,
        *,
        visibility: frozenset[str] | None = None,
    ) -> Event:
        """Ajoute une locution : normalise le texte brut et calcule les
        bornes des ticks fermés (A.20) — les points de coupure de la
        famille complète plus la fin du texte — avant insertion. Le texte
        peut être partiel : l'événement se prolonge par `extend_locution`
        tant qu'il est le dernier événement du transcript (production
        incrémentale, A.12/A.14/A.17). Le cœur effectue l'ajout avec le
        contenu canonique (A.24) et snapshot l'état courant (A.25)."""
        if speaker not in self.participants:
            raise ValueError(f"participant inconnu : {speaker}")
        text = normalize(raw_text, number_converter=self._number_converter)
        cuts = tuple(c.position for c in cut_points(text)) + (len(text),)
        return self._core.add_locution(speaker, text, cuts, visibility=visibility)

    def extend_locution(self, raw_text: str) -> tuple[str, tuple[int, ...]]:
        """Prolonge la dernière locution du transcript en cours de
        production incrémentale (A.12, A.17).

        Pas d'index d'événement : l'opération porte structurellement sur le
        dernier événement du transcript — opérer sur un événement non dernier
        est inexprimable (le moteur supprime d'abord le contenu qui suit,
        `delete_after`). Contrat de frontière de mot (A.17) : le texte brut
        commence par un espace — les chunks sont séparés sur des frontières
        de mot, un chunk ne se termine jamais sur un mot ou un numéro
        incomplet (le moteur tamponne le mot incomplet, phase 2). L'extension
        ne calcule que le nouveau chunk : le chunk est normalisé avec le
        texte normalisé précédent comme contexte, et ses points de coupure
        (A.20) sont calculés sur la partie normalisée — le cœur reçoit le
        contenu canonique (A.24) et greffe la partie, sans recalcul. Plus de
        base brute : rien n'est re-normalisé. Un texte tronqué ne finit
        jamais par un espace (aucun tick n'est un espace seul, A.18) : pas
        de cas de couture particulier.

        Renvoie la partie canonique appliquée `(texte, coupures)` — le
        contenu exact que le moteur diffuse aux répliques (A.24). Les
        coupures de la partie sont strictement positives dans l'espace de
        tête de la partie (convention des bornes, A.20) : la borne de tête
        est la coupure finale de la base, pas une coupure de la partie."""
        if len(self._core) == 0:
            raise ValueError("le transcript est vide")
        if not raw_text.startswith(" "):
            raise ValueError("le texte d'extension doit commencer par un espace")
        event = self._core.event(len(self._core) - 1)
        if event.type is not EventType.LOCUTION:
            raise ValueError("l'événement n'est pas une locution")
        chunk = normalize_chunk(
            raw_text, number_converter=self._number_converter, context=event.text
        )
        if not chunk:
            raise ValueError("le texte doit être non vide")
        part = " " + chunk
        cuts = tuple(c.position for c in cut_points(part)) + (len(part),)
        self._core.extend_locution(part, cuts)
        return part, cuts

    def add_silence(self, ticks: int, visibility: frozenset[str] | None = None) -> Event:
        """Ajoute un silence de durée initiale `ticks`, strictement positive
        (A.19) : la durée est le contenu de l'événement, comme le texte d'une
        locution — pas de silence sans durée, pas de « silence ouvert ».
        Elle s'accumule par `extend_silence` tant que l'événement est le
        dernier du transcript, figée ensuite (A.13/A.14/A.17). Le cœur
        effectue l'ajout et snapshot l'état courant (A.25)."""
        return self._core.add_silence(ticks, visibility=visibility)

    def extend_silence(self, ticks: int) -> None:
        """Accumule des ticks dans le dernier silence du transcript (A.13,
        A.17, A.19).

        La durée du silence — son contenu — s'accumule au fil du présent,
        comme le texte d'une locution (A.12) ; elle est strictement positive
        dès la création (A.19). Pas d'index d'événement :
        l'opération porte structurellement sur le dernier événement du
        transcript — opérer sur un événement non dernier est inexprimable
        (le moteur supprime d'abord le contenu qui suit, `delete_after`).
        """
        self._core.extend_silence(ticks)

    def commit_to(self, marker: Marker) -> None:
        """Avance le présent partagé sur un marqueur (A.14) : tout ce qui
        précède devient le passé immuable.

        Monotone au sens de l'ordre lexicographique des marqueurs (A.19) :
        chaque événement ayant une durée d'au moins un tick, un marqueur
        strictement avant le présent n'a jamais un tick absolu supérieur —
        le présent ne recule jamais. Le seul cas de tick absolu égal est la
        ré-expression en arrière de la même frontière (la face précédente de
        l'instant) : elle est rejetée. Le marqueur doit pointer dans le
        contenu existant.
        """
        _validate_marker(marker, self._core)
        if marker < self._present:
            raise ValueError("le présent ne recule pas")
        self._present = Marker(marker.event_index, marker.boundary)

    def delete_after(self, marker: Marker) -> None:
        """Supprime tout ce qui suit le marqueur (A.14).

        L'événement contenant le marqueur est tronqué à son tick — ou
        supprimé si le marqueur est à son début — et les événements suivants
        sont supprimés, avec leurs annotations au-delà de la coupure. Le
        marqueur doit être au présent ou après (ordre lexicographique,
        A.19) : on ne supprime jamais du contenu commité. C'est l'opération
        d'interruption (I.4) et de jet de la spéculation (III.3).

        Le repli d'état est O(1) (A.22) : les snapshots du préfixe gardé
        sont invariants (A.17) — l'état courant est replié une fois depuis
        le snapshot du dernier événement gardé plus ses effets (annotations
        déjà filtrées) ; une action jetée par la coupure perd son effet.
        La troncature de la donnée est celle du cœur (A.24).
        """
        _validate_marker(marker, self._core)
        if marker < self._present:
            raise ValueError("on ne supprime pas du contenu commité")
        self._core.delete_after(marker)
        # Le présent, s'il pointait sur un événement supprimé, est réexprimé
        # à la même position absolue : la fin de l'événement précédent.
        kept = len(self._core)
        if self._present.event_index >= kept:
            end = kept - 1
            self._present = (
                Marker(end, self._core.event_tick_count(self._core.event(end)))
                if end >= 0
                else Marker(event_index=-1, boundary=0)
            )

    def add_annotation(
        self,
        type: AnnotationType,
        author: str,
        visibility: frozenset[str],
        content: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Annotation:
        """Rattache une annotation au dernier événement du transcript, sur
        son dernier tick (I.2, A.17).

        Pas d'index d'événement ni de position : l'annotation porte
        structurellement sur le dernier événement du transcript, et la
        position est dérivée de son dernier tick — l'index k (0-based) du
        tick que l'annotation ferme, posé à sa borne droite `cuts[k]`
        (locution, A.20) ou à `duration_ticks - 1` (silence, durée
        strictement positive, A.19). La position n'est pas un champ de
        l'annotation : c'est la clé de la map `annotations`. Une
        action à un instant invalide tout ce qui suit — la suite de la
        locution intègre l'annotation (I.4) — : le moteur supprime d'abord le
        contenu qui suit le tick d'insertion (`delete_after`) puis ajoute
        l'annotation en bout de transcript (obligation du moteur, phase 2).
        Plusieurs annotations peuvent partager la même position (I.2 :
        annotations parallèles) ; le module n'impose aucune borne au nombre
        d'annotations par position (l'arbitrage des actions concurrentes est
        un point du moteur, A.17).

        Valide l'état (I.7, I.9, A.22) : jamais lever une main déjà levée ni
        baisser une main baissée ; une demande d'aparté est joueur
        uniquement, sans demande en attente en double, et son annulation
        suppose une demande en attente ; un octroi de document ne se fait
        pas en double, une révocation suppose l'accès, les destinataires
        étant présents, non vides et connus. L'attachement (position
        dérivée du dernier tick) est celui du cœur (A.24).
        """
        if len(self._core) == 0:
            raise ValueError("le transcript est vide")
        event = self._core.event(len(self._core) - 1)
        if event.type not in (EventType.LOCUTION, EventType.SILENCE):
            raise ValueError("une annotation ne se rattache qu'à une locution ou à un silence")
        if author not in self.participants:
            raise ValueError(f"participant inconnu : {author}")
        if author not in visibility:
            raise ValueError("l'auteur d'une annotation doit la percevoir")
        if not visibility <= event.visibility:
            raise ValueError("la visibilité d'une annotation ne dépasse pas celle de son événement")
        if type in (AnnotationType.DOCUMENT_GRANT, AnnotationType.DOCUMENT_REVOKE):
            # l'annotation référence un document enregistré (I.2) : contrôle à
            # l'ajout, pas une KeyError au rendu.
            if (payload or {}).get("document_id") not in self._core.documents:
                raise ValueError("document_id manquant ou document non enregistré")
        self._validate_annotation_state(type, author, dict(payload or {}))
        return self._core.add_annotation(
            type, author, visibility, content=content, payload=payload
        )

    def add_document(self, document: Document) -> None:
        self._core.add_document(document)

    @property
    def documents(self) -> dict[str, Document]:
        return self._core.documents

    def document(self, document_id: str) -> Document:
        return self._core.document(document_id)

