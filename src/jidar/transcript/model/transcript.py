"""Le transcript du moteur (conception 2.7) : le cœur, plus le présent, la
validation des actions et le calcul du contenu canonique.
"""

import copy
from typing import Any

from ..cut_points import cut_points
from ..normalization import NumberConverter, normalize_chunk
from .core import TranscriptCore
from .entities import (
    Annotation,
    AnnotationType,
    Document,
    EndCause,
    Event,
    EventEnd,
    EventType,
    GameState,
    Marker,
    Participant,
    ParticipantRole,
)


class Transcript:
    """Le transcript du moteur (spec I.1, conception 2.7) : le cœur, plus

    - la normalisation et le calcul du contenu canonique (conception 2.3) ;
    - le présent (`present`, `commit_to`) — ce qui le précède est le passé,
      immuable ; ce qui le suit est le futur anticipé (spec I.3) ;
    - le refus de supprimer du contenu commité (`delete_after`) ;
    - la validation des actions contre l'état du monde (conception 2.6) ;
    - le filtrage des événements par participant (`projects_to`).

    Il ne contient jamais de slot `SKIP` : `skip_event` est réservé aux
    copies des participants.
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
        """Le présent (spec I.3) : la frontière jusqu'où la conversation a été
        diffusée aux humains. Initialement `Marker(-1, 0)`.

        Le présent n'est jamais nommé au début d'un événement (conception
        2.7) : à la fin de l'événement k, il vaut `(k, durée)` tant que
        l'ouverture du suivant n'est pas diffusée, puis passe à `(k + 1, 1)`
        au moins — la fin de k part avec cette ouverture (spec I.3).
        """
        return self._present

    @property
    def state(self) -> GameState:
        """L'état du monde courant (conception 2.6) : celui auquel la prochaine
        action s'exerce.
        """
        return self._core.state

    def state_at(self, marker: Marker) -> GameState:
        """L'état du monde au marqueur (voir `TranscriptCore.state_at`)."""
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

    def absolute_tick(self, event_index: int) -> int:
        """Tick absolu du début de l'événement (`start_tick`)."""
        return self._core.absolute_tick(event_index)

    def projects_to(self, event: Event, participant_id: str) -> bool:
        """La copie de `participant_id` porte-t-elle l'événement — lui est-il
        visible (conception 3.2) ? Sinon le moteur lui transmet un slot
        `SKIP`."""
        return participant_id in event.visibility

    def validate_aside_event(
        self, type: EventType, payload: dict[str, Any], at: Marker | None = None
    ) -> None:
        """Contrôle un événement d'aparté (spec I.8) contre l'état au marqueur
        `at` — par défaut, l'état courant, celui de la fin du transcript ;
        lève `ValueError` s'il est invalide."""
        state = self.state if at is None else self.state_at(at)
        match type:
            case EventType.ASIDE_START:
                self._validate_aside_start(payload, state)
            case EventType.ASIDE_ADD_PARTICIPANT:
                self._validate_aside_member(payload, state, adding=True)
            case EventType.ASIDE_REMOVE_PARTICIPANT:
                self._validate_aside_member(payload, state, adding=False)
            case EventType.ASIDE_END:
                if not state.aside:
                    raise ValueError("aucun aparté en cours")
            case _:
                raise ValueError(f"pas un événement d'aparté : {type}")

    def _validate_aside_start(self, payload: dict[str, Any], state: GameState) -> None:
        """Contrôles d'un `ASIDE_START` (spec I.8) : pas d'aparté en cours,
        participants non vides, sans doublon, connus, MJ compris.
        """
        if state.aside:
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
        self, payload: dict[str, Any], state: GameState, adding: bool
    ) -> None:
        """Contrôles d'un ajout ou d'un retrait de participant (spec I.8) : aparté
        en cours, participant connu — non membre à l'ajout, membre autre que le
        MJ au retrait.
        """
        if not state.aside:
            raise ValueError("aucun aparté en cours")
        participant_id = payload.get("participant")
        if not participant_id:
            raise ValueError("participant manquant dans le payload de l'aparté")
        if participant_id not in self.participants:
            raise ValueError(f"participant inconnu : {participant_id}")
        in_aside = participant_id in state.aside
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
        """Contrôles d'état d'une annotation (spec I.7, I.9) : mains, demandes
        d'aparté (joueur uniquement, une seule en attente), accès aux documents
        (destinataires connus, pas d'octroi en double, révocation d'un accès
        existant). L'arbitrage des actions concurrentes est l'affaire du moteur.
        """
        state = self.state
        match type:
            case AnnotationType.HAND_RAISE if author in state.hands_raised:
                raise ValueError("la main est déjà levée")
            case AnnotationType.HAND_LOWER if author not in state.hands_raised:
                raise ValueError("la main est déjà baissée")
            case AnnotationType.ASIDE_REQUEST:
                if self.participant(author).role is not ParticipantRole.PLAYER:
                    raise ValueError("la demande d'aparté est réservée aux joueurs")
                if author in state.aside_requests:
                    raise ValueError("une demande d'aparté est déjà en attente")
            case AnnotationType.ASIDE_REQUEST_CANCEL if author not in state.aside_requests:
                raise ValueError("aucune demande d'aparté en attente")
            case AnnotationType.DOCUMENT_GRANT | AnnotationType.DOCUMENT_REVOKE:
                self._validate_document_access(type, payload, state)

    def _validate_document_access(
        self, type: AnnotationType, payload: dict[str, Any], state: GameState
    ) -> None:
        """Contrôles d'un octroi ou d'une révocation (spec I.9) : destinataires
        connus, pas d'octroi en double, révocation d'un accès existant."""
        participants = payload.get("participants")
        if not participants:
            raise ValueError("participants manquants dans le payload du document")
        for participant_id in participants:
            if participant_id not in self.participants:
                raise ValueError(f"participant inconnu : {participant_id}")
        pairs = {(payload["document_id"], participant_id) for participant_id in participants}
        if type is AnnotationType.DOCUMENT_GRANT and pairs & state.documents:
            raise ValueError("le document est déjà remis à ce participant")
        if type is AnnotationType.DOCUMENT_REVOKE and not pairs <= state.documents:
            raise ValueError("le document n'est pas remis à ce participant")

    def add_event(self, type: EventType, *, payload: dict[str, Any] | None = None) -> Event:
        """Ajoute un événement d'aparté après validation (spec I.8). Les locutions
        passent par `add_locution`, les silences par `add_silence`.

        L'aparté est transparent : ses événements sont visibles de tous.
        L'ajout d'un participant et la fin de l'aparté portent l'état des mains
        du monde (`hands_raised`), pour les copies qui ont manqué des
        changements de main (conception 2.6).
        """
        payload = dict(payload or {})
        self.validate_aside_event(type, payload)
        self._check_successor(type)
        if type in (EventType.ASIDE_ADD_PARTICIPANT, EventType.ASIDE_END):
            payload["hands_raised"] = sorted(self.state.hands_raised)
        event = self._core.add_event(type, payload=payload)
        return event

    def add_locution(self, speaker: str, raw_text: str | None = None) -> Event:
        """Ouvre une locution — son tick d'ouverture, sans texte (spec I.3) —
        et, si `raw_text` est donné, y ajoute ce premier texte
        (`extend_locution`). La locution se prolonge par `extend_locution`.
        Sa visibilité est celle du contenu (`content_visibility`).
        """
        if speaker not in self.participants:
            raise ValueError(f"participant inconnu : {speaker}")
        self._check_successor(EventType.LOCUTION, speaker)
        part = None if raw_text is None else self.canonical_part(raw_text, "")
        event = self._core.add_locution(speaker, visibility=self.content_visibility)
        if part is not None:
            self._core.extend_locution(*part)
        return event

    def extend_locution(self, raw_text: str) -> tuple[str, tuple[int, ...]]:
        """Prolonge la dernière locution par un morceau de texte brut (conception
        2.3).

        Contrat de frontière de mot : un morceau qui suit du texte commence par
        une espace — une locution est produite par morceaux coupés entre deux
        mots, si bien que les ticks existants ne changent jamais ; le premier
        morceau, non. Le morceau est normalisé avec le texte qui précède comme
        contexte, puis découpé seul.

        Renvoie la partie canonique ajoutée `(texte, bornes)`, exactement ce que
        le moteur transmet aux copies ; les bornes sont exprimées dans l'espace
        de la partie.
        """
        if len(self._core) == 0:
            raise ValueError("le transcript est vide")
        event = self._core.event(len(self._core) - 1)
        if event.type is not EventType.LOCUTION:
            raise ValueError("l'événement n'est pas une locution")
        if event.text and not raw_text.startswith(" "):
            raise ValueError("le texte d'extension doit commencer par un espace")
        part, cuts = self.canonical_part(raw_text, event.text)
        self._core.extend_locution(part, cuts)
        return part, cuts

    def canonical_part(self, raw_text: str, context: str) -> tuple[str, tuple[int, ...]]:
        """Le contenu canonique d'un morceau de locution (conception 2.3) : le
        texte normalisé — précédé d'une espace s'il suit du texte — et les
        bornes de ses ticks."""
        chunk = normalize_chunk(raw_text, number_converter=self._number_converter, context=context)
        if not chunk:
            raise ValueError("le texte doit être non vide")
        part = " " + chunk if context else chunk
        return part, tuple(c.position for c in cut_points(part)) + (len(part),)

    def extend_locution_canonical(self, text: str, cuts: tuple[int, ...]) -> None:
        """Prolonge la dernière locution par une partie déjà canonique — la fin
        d'un texte humain remise après une insertion (conception 4.4) : le
        texte a déjà été normalisé et découpé, il n'est ni re-normalisé ni
        re-découpé."""
        self._core.extend_locution(text, cuts)

    def add_silence(self, ticks: int) -> Event:
        """Ajoute un silence : son tick d'ouverture et `ticks ≥ 0` ticks de
        silence ; il se prolonge par `extend_silence` tant qu'il est le dernier
        événement. Sa visibilité est celle du contenu (`content_visibility`).
        """
        self._check_successor(EventType.SILENCE)
        return self._core.add_silence(ticks, visibility=self.content_visibility)

    @property
    def content_visibility(self) -> frozenset[str]:
        """La visibilité d'un nouveau contenu, locution ou silence (spec I.1,
        I.8) : les membres de l'aparté en cours, sinon tous."""
        return self.state.aside or self.all_participant_ids

    def _check_successor(self, type: EventType, speaker: str | None = None) -> None:
        """La fin dit ce qui suit (spec I.2, conception 2.4) : après une
        locution ou un silence, l'événement que désigne sa fin — un silence
        après `STOP_SPEAKING` ou `START_SILENCE`, une locution de X après
        `TAKE_FLOOR` de X, l'événement d'aparté correspondant après une cause
        d'aparté ; après un événement d'aparté, un silence. Une locution ou un
        silence sans fin est en cours : rien ne le suit."""
        if not len(self._core):
            return
        last = self._core.event(len(self._core) - 1)
        if last.type not in (EventType.LOCUTION, EventType.SILENCE):
            if type is not EventType.SILENCE:
                raise ValueError("un événement d'aparté est suivi d'un silence")
            return
        if last.end is None:
            raise ValueError("le dernier événement est en cours : il n'a pas de fin")
        match last.end.cause:
            case EndCause.STOP_SPEAKING | EndCause.START_SILENCE:
                ok = type is EventType.SILENCE
            case EndCause.TAKE_FLOOR:
                ok = type is EventType.LOCUTION and speaker == last.end.author
            case cause:
                ok = type is _ASIDE_EVENT_OF[cause]
        if not ok:
            raise ValueError(
                f"la fin {last.end.cause.value} de {last.end.author} n'ouvre pas cet événement"
            )

    def extend_silence(self, ticks: int) -> None:
        """Prolonge le dernier événement, un silence, de `ticks` ticks."""
        self._core.extend_silence(ticks)

    def end_event(self, cause: EndCause, author: str) -> EventEnd:
        """Fixe la fin du dernier événement, une locution ou un silence
        (spec I.2) : l'action qui l'a terminé et son auteur, un participant
        connu qui perçoit l'événement. Seul le locuteur termine sa locution
        ou y commence un silence ; il ne se coupe pas la parole ; un silence
        ne se termine que par une prise de parole ou le pilotage d'un aparté,
        réservé au MJ."""
        if author not in self.participants:
            raise ValueError(f"participant inconnu : {author}")
        if not len(self._core):
            raise ValueError("le transcript est vide")
        event = self._core.event(len(self._core) - 1)
        if not self.projects_to(event, author):
            raise ValueError("l'auteur d'une fin doit percevoir l'événement")
        own = event.type is EventType.LOCUTION and event.speaker == author
        match cause:
            case EndCause.STOP_SPEAKING | EndCause.START_SILENCE:
                if not own:
                    raise ValueError("seul le locuteur termine sa locution")
            case EndCause.TAKE_FLOOR:
                if own:
                    raise ValueError("le locuteur ne se coupe pas la parole")
            case _:
                if self.participant(author).role is not ParticipantRole.GAME_MASTER:
                    raise ValueError("le pilotage d'un aparté est réservé au MJ")
        return self._core.end_event(cause, author)

    def remove_end(self) -> EventEnd:
        """Retire la fin du dernier événement (conception 2.4) : une coupure à
        sa frontière de fin la remplace (conception 4.4). La fin du dernier
        événement n'est jamais diffusée : elle part avec l'ouverture du
        suivant (spec I.3)."""
        end = self._core.remove_end()
        if end is None:
            raise ValueError("le dernier événement n'a pas de fin")
        return end

    def commit_to(self, marker: Marker) -> None:
        """Avance le présent au marqueur (spec I.3) : ce qui précède devient le
        passé. Le présent ne recule jamais (ordre des marqueurs, conception 1) ;
        le marqueur doit désigner une frontière existante.
        """
        self._core.validate_marker(marker)
        if marker < self._present:
            raise ValueError("le présent ne recule pas")
        self._present = marker

    def load(self, past: TranscriptCore, present: Marker | None = None) -> None:
        """Charge un passé dans un transcript vide (reprise d'une partie,
        conception 4.7) : une copie du cœur, le présent au marqueur donné —
        dans le dernier événement, après son tick d'ouverture ; ce qui le
        suit est du futur anticipé (la fin du mot en cours) — ou à sa fin.
        Le passé a les mêmes participants et pas de slot `SKIP` ;
        `ValueError` sinon."""
        if len(self._core):
            raise ValueError("le transcript n'est pas vide")
        if past.participants != self._core.participants:
            raise ValueError("le passé n'a pas les participants de la partie")
        if any(event.type is EventType.SKIP for event in past.events):
            raise ValueError("le passé d'une partie n'a pas de slot SKIP")
        last = len(past) - 1
        end = Marker(last, past.event(last).duration_ticks) if last >= 0 else Marker(-1, 0)
        if present is not None and not (present.event_index == last
                                        and 1 <= present.boundary <= end.boundary):
            raise ValueError(f"présent hors du dernier événement du passé : {present}")
        self._core = copy.deepcopy(past)
        self._present = present or end

    def core_until(self, marker: Marker) -> TranscriptCore:
        """Une copie du cœur, sans ce qui suit le marqueur (l'enregistrement
        d'une partie s'arrête au présent, conception 8)."""
        core = copy.deepcopy(self._core)
        core.delete_after(marker)
        return core

    def delete_after(self, marker: Marker) -> None:
        """Supprime tout ce qui suit le marqueur (conception 2.4) — interruption,
        ou jet du futur anticipé (spec I.3). Le marqueur doit être au présent ou
        après : on ne supprime jamais du contenu commité. Si le présent désignait
        un événement supprimé, il est réexprimé à la fin de l'événement
        précédent, le même instant.
        """
        self._core.validate_marker(marker)
        if marker < self._present:
            raise ValueError("on ne supprime pas du contenu commité")
        self._core.delete_after(marker)
        # Le présent, s'il pointait sur un événement supprimé, est réexprimé
        # à la même position absolue : la fin de l'événement précédent.
        kept = len(self._core)
        if self._present.event_index >= kept:
            end = kept - 1
            self._present = (
                Marker(end, self._core.event(end).duration_ticks)
                if end >= 0
                else Marker(event_index=-1, boundary=0)
            )

    def remove_annotation(self, type: AnnotationType, author: str) -> Annotation:
        """Retire de la dernière frontière l'annotation de ce type et de cet
        auteur (conception 2.4) — un geste humain annulé avant d'avoir été
        entendu (spec II.1). La frontière doit être après le présent : une
        annotation entendue appartient au passé.
        """
        if len(self._core) == 0:
            raise ValueError("le transcript est vide")
        last = len(self._core) - 1
        if Marker(last, self._core.event(last).duration_ticks) <= self._present:
            raise ValueError("on ne retire pas une annotation entendue")
        removed = self._core.remove_annotation(type, author)
        if removed is None:
            raise ValueError("aucune annotation de ce type et de cet auteur en dernière frontière")
        return removed

    def add_annotation(
        self,
        type: AnnotationType,
        author: str,
        content: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Annotation:
        """Rattache une annotation au dernier tick du dernier événement, une
        locution ou un silence (conception 2.5), après contrôle : auteur connu qui
        perçoit l'annotation, document enregistré, état (conception 2.6). Sa
        visibilité est celle de l'événement, sauf une demande d'aparté ou son
        annulation, perçue du MJ et du demandeur (spec I.7). Pour agir à une
        frontière antérieure, le moteur tronque d'abord (`delete_after`).
        """
        if len(self._core) == 0:
            raise ValueError("le transcript est vide")
        event = self._core.event(len(self._core) - 1)
        if event.type not in (EventType.LOCUTION, EventType.SILENCE):
            raise ValueError("une annotation ne se rattache qu'à une locution ou à un silence")
        if author not in self.participants:
            raise ValueError(f"participant inconnu : {author}")
        visibility = event.visibility
        if type in (AnnotationType.ASIDE_REQUEST, AnnotationType.ASIDE_REQUEST_CANCEL):
            visibility = frozenset({self.game_master().id, author}) & event.visibility
        if author not in visibility:
            raise ValueError("l'auteur d'une annotation doit percevoir l'événement")
        if type in (AnnotationType.DOCUMENT_GRANT, AnnotationType.DOCUMENT_REVOKE):
            # l'annotation référence un document enregistré : contrôle à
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


#: L'événement d'aparté qu'ouvre chaque cause de fin d'aparté (spec I.2).
_ASIDE_EVENT_OF = {
    EndCause.ASIDE_START: EventType.ASIDE_START,
    EndCause.ASIDE_ADD: EventType.ASIDE_ADD_PARTICIPANT,
    EndCause.ASIDE_REMOVE: EventType.ASIDE_REMOVE_PARTICIPANT,
    EndCause.ASIDE_END: EventType.ASIDE_END,
}
