"""Le moteur (conception 4) : une machine à états sans entrées-sorties, en
deux parties — la partie réactive tient le présent et diffuse aux humains,
la partie spéculative tient le marqueur d'anticipation et règle le futur
anticipé avec les participants LLM."""

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from jidar.protocol import (
    Action,
    EngineMessage,
    EngineMessageType,
    Interruption,
    LlmSegment,
    ParticipantMessage,
    ParticipantMessageType,
    ReplicaOperation,
)
from jidar.transcript import (
    SILENCE_TICK_DURATION,
    AnnotationType,
    EndCause,
    EventEnd,
    EventType,
    Marker,
    NumberConverter,
    PacingPolicy,
    Participant,
    Transcript,
    UniformPacing,
)

from .actions import (
    ASIDE_EVENTS,
    AXES,
    INSERTIONS,
    TOGGLES,
    annotation_visibility,
    gesture_invalid_reason,
    inscribed,
    invalid_reason,
    is_frozen,
    next_word_boundary,
)
from .policies import AnticipationPolicy, ArbitrationPolicy, LeadAnticipation, UniformArbitration
from .signals import (
    Ask,
    AskAnswered,
    Cancel,
    Command,
    Generate,
    Input,
    MessagesReceived,
    SegmentGenerated,
    SendToReactive,
    Wait,
    WaitElapsed,
)
from .writer import TranscriptWriter, annotation_operation, end_operation, tick_operations

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EngineConfig:
    """Paramètres du moteur (conception 4.5) : la durée d'un bloc de silence
    (X) et la taille d'un lot (M), en ticks ; X est un multiple de M. Un
    silence est créé avec X ticks, son tick d'ouverture compris, puis
    prolongé par blocs de X : ses lots restent complets."""

    silence_block: int = 10
    lot_size: int = 5

    def __post_init__(self) -> None:
        if self.lot_size <= 0 or self.silence_block <= 0:
            raise ValueError("les tailles de bloc et de lot doivent être strictement positives")
        if self.silence_block % self.lot_size:
            raise ValueError("la durée d'un bloc de silence doit être un multiple de M")


@dataclass
class _Lot:
    """Un lot posé aux participants spéculatifs et pas encore réglé. `end`
    est sa fin, raccourcie par une coupure à l'intérieur du lot (spec III.2,
    option) ; `asked_end`, la fin demandée."""

    event_index: int
    start: int
    end: int
    asked_end: int
    waiting: dict[int, str]  # demandes sans réponse : n° -> participant
    answers: list[tuple[str, Interruption]] = field(default_factory=list)


@dataclass(frozen=True)
class _HumanRest:
    """La fin d'un texte humain au-delà d'une frontière, en contenu
    canonique, et la fin de la locution si elle était connue : une insertion
    ne les jette pas (spec I.3)."""

    text: str
    cuts: tuple[int, ...]
    end: EventEnd | None


@dataclass(frozen=True)
class _Cut:
    """Une action de coupure (spec I.6) : son auteur, son espèce, et sa
    charge utile (la composition d'un aparté, …)."""

    author: str
    action: Action
    payload: dict = field(default_factory=dict)


@dataclass
class _Held:
    """Ce qu'un humain a transmis au-delà d'une coupure anticipée qui lui
    retire la parole (spec I.3) : la fin de son texte, les morceaux reçus
    depuis, et la fin de parole qu'il a signalée. Gardé tant que la coupure
    n'est pas entendue, remis si elle est jetée."""

    rest: _HumanRest | None
    end: EndCause | None
    chunks: list[str] = field(default_factory=list)


@dataclass
class _Floor:
    """Un état de la parole (conception 4.1), posé par une coupure : à qui —
    à personne après une action d'aparté ou une parole rendue —, depuis
    quelle frontière, et l'index de sa locution une fois commencée. Les
    paroles sont tenues hors du transcript, en pile : une troncature qui
    jette une coupure anticipée rend la parole à celui qui l'avait. Une
    parole s'achève avec la fin de sa locution (spec I.2).

    `aside` : la coupure d'aparté qui a posé cet état, pour remettre son
    événement s'il est dépilé par une action à la même frontière. `held` :
    ce que l'humain a transmis au-delà de la coupure anticipée qui lui a
    retiré la parole."""

    participant_id: str | None
    since: Marker
    locution: int | None = None
    aside: _Cut | None = None
    held: _Held | None = None


@dataclass(frozen=True)
class _Candidate:
    """Une action valide d'un participant spéculatif dans un lot."""

    boundary: int
    participant_id: str
    action: Action
    payload: dict = field(default_factory=dict, compare=False)


class Engine:
    """Le moteur (conception 4).

    Machine à états pure : `start()` puis `handle(événement)` renvoient les
    ordres à exécuter (conception 4.6) ; le moteur n'attend jamais et
    n'appelle rien de bloquant.

    - La **partie réactive** tient le présent : elle diffuse le transcript
      tick par tick aux participants réactifs, au rythme de la politique de
      rythme, et traite leurs messages (conception 4.2).
    - La **partie spéculative** tient le marqueur d'anticipation : elle pose
      les lots aux participants spéculatifs, matérialise leurs actions et
      produit la suite — silence, segment suivant (conception 4.3).

    Le présent ne dépasse jamais le marqueur d'anticipation.

    La parole est tenue hors du transcript, en pile (`_floors`) : à qui,
    depuis quelle frontière, et sa locution ; elle s'achève avec la fin de
    sa locution. Une coupure empile ; une troncature dépile les paroles
    prises après elle.

    Le moteur tient aussi l'état déclaré de chaque humain (`_declared`,
    spec II.1) : les axes — main, demande d'aparté — qu'il a posés par ses
    gestes. Le transcript s'y conforme à la première frontière permise, et
    de nouveau après chaque action.
    """

    def __init__(
        self,
        participants: Sequence[Participant],
        *,
        reactive_ids: Iterable[str] = (),
        speculative_ids: Iterable[str] = (),
        config: EngineConfig = EngineConfig(),
        pacing: PacingPolicy | None = None,
        anticipation: AnticipationPolicy | None = None,
        arbitration: ArbitrationPolicy | None = None,
        number_converter: NumberConverter | None = None,
    ):
        self._reactive = tuple(reactive_ids)
        self._speculative = tuple(speculative_ids)
        known = {p.id for p in participants}
        if set(self._reactive) & set(self._speculative):
            raise ValueError("un participant est réactif ou spéculatif, pas les deux")
        if not set(self._reactive) | set(self._speculative) <= known:
            raise ValueError("participant inconnu")
        self._config = config
        self._pacing = pacing or UniformPacing()
        self._anticipation_policy = anticipation or LeadAnticipation(2 * config.silence_block)
        self._arbitration = arbitration or UniformArbitration()
        self._transcript = Transcript(list(participants), number_converter=number_converter)
        self._outbox: list[Command] = []
        self._writer = TranscriptWriter(self._transcript, self._speculative, self._outbox.append)
        self._anticipation = Marker(-1, 0)
        self._floors: list[_Floor] = []
        self._declared: dict[str, frozenset[AnnotationType]] = {
            participant_id: frozenset() for participant_id in self._reactive
        }
        self._lot: _Lot | None = None
        self._generation: tuple[int, str] | None = None  # (n° de demande, participant)
        self._wait: int | None = None
        self._last_id = 0

    @property
    def transcript(self) -> Transcript:
        return self._transcript

    @property
    def anticipation(self) -> Marker:
        """Le marqueur d'anticipation : tout ce qui le précède est réglé."""
        return self._anticipation

    def start(self) -> list[Command]:
        """Ouvre la partie (conception 4.1) : le silence d'ouverture, le présent
        et le marqueur d'anticipation à (0, 0)."""
        if len(self._transcript):
            raise RuntimeError("la partie est déjà ouverte")
        self._open_silence(visibility=None)
        self._transcript.commit_to(Marker(0, 0))
        self._anticipation = Marker(0, 0)
        return self._flush()

    def handle(self, signal: Input) -> list[Command]:
        """Traite un événement et renvoie les ordres à exécuter."""
        match signal:
            case MessagesReceived(messages):
                self._on_messages(messages)
            case AskAnswered(request_id, actions):
                self._on_answer(request_id, actions)
            case SegmentGenerated(request_id, segment):
                self._on_segment(request_id, segment)
            case WaitElapsed(wait_id):
                if wait_id == self._wait:
                    self._wait = None
        return self._flush()

    def _flush(self) -> list[Command]:
        while self._speculate() or self._diffuse():
            pass
        commands = list(self._outbox)
        self._outbox.clear()
        return commands

    # --- Partie réactive -----------------------------------------------------

    def _diffuse(self) -> bool:
        """Diffuse le tick suivant aux participants réactifs, s'il est
        anticipé et qu'aucune attente de rythme n'est en cours."""
        if self._wait is not None:
            return False
        tick = self._next_tick()
        if tick is None or self._anticipation < Marker(tick[0], tick[1] + 1):
            return False
        event_index, index = tick
        self._transcript.commit_to(Marker(event_index, index + 1))
        for participant_id in self._reactive:
            for operation in tick_operations(self._transcript, event_index, index, participant_id):
                self._send(participant_id, EngineMessage(EngineMessageType.OPERATION, operation))
        self._wait = self._new_id()
        self._outbox.append(Wait(self._wait, self._tick_duration(event_index, index)))
        return True

    def _next_tick(self) -> tuple[int, int] | None:
        """Le tick qui suit le présent : (événement, tick), ou rien."""
        present = self._transcript.present
        if present.event_index >= 0 and present.boundary < self._duration(present.event_index):
            return present.event_index, present.boundary
        if present.event_index + 1 < len(self._transcript):
            return present.event_index + 1, 0
        return None

    def _tick_duration(self, event_index: int, index: int) -> float:
        """La durée d'un tick : rien pour un tick d'ouverture (spec I.3),
        la politique de rythme pour un tick de texte, le pas du silence."""
        event = self._transcript.event(event_index)
        if index == 0:
            return 0.0
        if event.type is EventType.LOCUTION:
            return self._pacing.tick_duration(index, event.ticks)
        return SILENCE_TICK_DURATION

    def _on_messages(self, messages: Sequence[tuple[str, ParticipantMessage]]) -> None:
        retained = self._retained_human_cut(messages)
        for participant_id, message in messages:
            if participant_id not in self._reactive:
                logger.warning("message d'un participant non réactif : %s", participant_id)
                continue
            if message.type is ParticipantMessageType.LOCUTION:
                self._on_text(participant_id, message.data)
                continue
            action = message.data.kind
            if action in _HUMAN_CUTS:
                if retained is not None and retained.author == participant_id:
                    # une coupure humaine, au présent (conception 4.2)
                    self._act(self._transcript.present, (), retained)
                    retained = None
            elif action in (Action.STOP_SPEAKING, Action.START_SILENCE):
                self._on_stop(participant_id, EndCause(action.value))
            else:
                self._on_gesture(participant_id, action)

    def _retained_human_cut(
        self, messages: Sequence[tuple[str, ParticipantMessage]]
    ) -> _Cut | None:
        """La coupure humaine retenue parmi des messages reçus ensemble
        (conception 4.2) : les coupures valides au présent — une par
        participant —, départagées par l'`ArbitrationPolicy`."""
        valid: dict[str, _Cut] = {}
        for participant_id, message in messages:
            if participant_id not in self._reactive or _action_of(message) not in _HUMAN_CUTS:
                continue
            cut = _Cut(participant_id, message.data.kind, message.data.payload)
            reason = self._human_cut_reason(cut)
            if reason:
                logger.warning("action de %s ignorée : %s", participant_id, reason)
            elif reason is None:
                valid.setdefault(participant_id, cut)
        if not valid:
            return None
        return valid[self._arbitrate(sorted(valid))]

    def _human_cut_reason(self, cut: _Cut) -> str | None:
        """Pourquoi une coupure humaine est-elle refusée au présent ? `None` si
        elle est valide ; une chaîne vide si elle est sans objet — reprendre
        une parole qu'on a déjà."""
        present = self._transcript.present
        if cut.action is Action.TAKE_FLOOR:
            if self._speaker() == cut.author or self._held_of(cut.author) is not None:
                return ""
            if is_frozen(self._transcript, cut.author, present):
                return "participant gelé par un aparté"
            return None
        return invalid_reason(self._transcript, cut.author, cut.action, present, cut.payload)

    def _arbitrate(self, candidates: Sequence[str]) -> str:
        """Départage des participants (spec I.6) ; la politique n'est consultée
        que s'il y a bien plusieurs candidats."""
        if len(candidates) == 1:
            return candidates[0]
        return self._arbitration.choose(candidates, self._transcript)

    def _on_text(self, participant_id: str, text: str) -> None:
        """Un morceau de texte humain : il ouvre la locution de celui qui a reçu
        la parole, ou prolonge la sienne."""
        if not text.strip():
            return
        if self._speaker() == participant_id:
            self._speak(text)
            return
        held = self._held_of(participant_id)
        if held is not None and held.end is None:
            held.chunks.append(text)
            return
        # normal : un humain qui a perdu la parole peut encore taper (spec II.1)
        logger.info("texte hors tour ignoré : %s", participant_id)

    def _on_stop(self, participant_id: str, cause: EndCause) -> None:
        """La fin de parole humaine (spec II.1) : la locution se termine à la
        fin du texte transmis, achevée (`stop_speaking`) ou non
        (`start_silence`, sur inactivité) ; sans texte, la parole est
        rendue."""
        if self._speaker() == participant_id:
            self._end_floor(cause)
            return
        held = self._held_of(participant_id)
        if held is not None and held.end is None:
            held.end = cause
            return
        logger.info("fin de parole hors tour ignorée : %s", participant_id)

    def _on_gesture(self, participant_id: str, action: Action) -> None:
        """Un geste humain (spec II.1) : il modifie l'état déclaré, que le
        transcript inscrit à la première frontière permise."""
        declared = self._declared[participant_id]
        reason = gesture_invalid_reason(self._transcript, participant_id, action, declared)
        if reason:
            logger.warning("action de %s ignorée : %s", participant_id, reason)
            return
        axis, sets = TOGGLES[action]
        self._declared[participant_id] = declared | {axis} if sets else declared - {axis}
        self._act(self._gesture_frontier(), ())

    def _gesture_frontier(self) -> Marker:
        """La première frontière permise à partir du présent : à la frontière
        entre mots suivante s'il est au milieu d'un mot (spec II.1)."""
        present = self._transcript.present
        if present.event_index < 0:
            return present
        event = self._transcript.event(present.event_index)
        boundary = max(present.boundary, 1)  # avant le premier tick d'ouverture
        if event.type is EventType.LOCUTION:
            boundary = next_word_boundary(event, boundary)
        return Marker(present.event_index, boundary)

    # --- Partie spéculative --------------------------------------------------

    def _speculate(self) -> bool:
        """Fait avancer l'anticipation d'un pas : poser un lot, franchir la fin
        d'un événement, ou produire la suite au bout du transcript."""
        if self._lot is not None:
            return False
        event_index, boundary = self._anticipation.event_index, self._anticipation.boundary
        if event_index >= 0 and boundary < self._duration(event_index):
            self._pose_lot()
            return True
        if event_index + 1 < len(self._transcript):
            self._anticipation = Marker(event_index + 1, 0)
            return True
        return self._produce()

    def _pose_lot(self) -> None:
        """Pose le lot qui commence au marqueur d'anticipation (conception 4.3) ;
        sans participant à interroger, le marqueur passe à la fin de
        l'événement."""
        event_index, start = self._anticipation.event_index, self._anticipation.boundary
        event = self._transcript.event(event_index)
        duration = event.duration_ticks
        asked = [
            pid
            for pid in self._speculative
            if self._transcript.projects_to(event, pid)
            and not is_frozen(self._transcript, pid, self._anticipation)
        ]
        if event.type not in (EventType.LOCUTION, EventType.SILENCE) or not asked:
            self._anticipation = Marker(event_index, duration)
            return
        end = min(start + self._config.lot_size, duration)
        lot = _Lot(event_index, start, end, end, waiting={})
        for participant_id in asked:
            request_id = self._new_id()
            lot.waiting[request_id] = participant_id
            self._outbox.append(Ask(request_id, participant_id, event_index, start, end))
        self._lot = lot

    def _on_answer(self, request_id: int, actions: Sequence[Interruption]) -> None:
        lot = self._lot
        if lot is None or request_id not in lot.waiting:
            return  # réponse à une demande annulée
        participant_id = lot.waiting.pop(request_id)
        lot.answers.extend((participant_id, action) for action in actions)
        if not lot.waiting:
            self._settle(lot)

    def _settle(self, lot: _Lot) -> None:
        """Règle un lot (conception 4.4) : la frontière la plus précoce
        l'emporte ; à cette frontière, toutes les insertions, et une seule
        coupure."""
        self._lot = None
        candidates = [
            _Candidate(action.boundary, participant_id, action.kind, action.payload)
            for participant_id, action in lot.answers
            # au-delà d'un raccourci, la réponse est caduque, pas invalide
            if not lot.end < action.boundary <= lot.asked_end
            and self._is_valid_in_lot(lot, participant_id, action)
        ]
        if not candidates:
            self._anticipation = Marker(lot.event_index, lot.end)
            return
        boundary = min(candidate.boundary for candidate in candidates)
        chosen = [candidate for candidate in candidates if candidate.boundary == boundary]
        insertions = list(
            dict.fromkeys((c.participant_id, c.action) for c in chosen if c.action in INSERTIONS)
        )
        frontier = Marker(lot.event_index, boundary)
        self._act(frontier, insertions, self._retained_cut(chosen))
        # le lot est réglé jusqu'à la frontière de l'action : personne n'a agi
        # avant elle
        self._anticipation = frontier

    def _retained_cut(self, chosen: Sequence[_Candidate]) -> _Cut | None:
        """La coupure retenue à une frontière (spec I.6) : commencer un silence
        cède à toute autre coupure ; entre les autres — prendre la parole,
        piloter un aparté —, l'`ArbitrationPolicy` départage les
        participants."""
        cuts = [c for c in chosen if c.action not in INSERTIONS]
        strong = [c for c in cuts if c.action is not Action.START_SILENCE]
        if strong:
            author = self._arbitrate(sorted({c.participant_id for c in strong}))
            cut = next(c for c in strong if c.participant_id == author)
        elif cuts:
            cut = cuts[0]
        else:
            return None
        return _Cut(cut.participant_id, cut.action, cut.payload)

    def _is_valid_in_lot(self, lot: _Lot, participant_id: str, action: Interruption) -> bool:
        if not lot.start < action.boundary <= lot.end:
            reason = f"frontière {action.boundary} hors du lot ]{lot.start}, {lot.end}]"
        else:
            marker = Marker(lot.event_index, action.boundary)
            reason = invalid_reason(
                self._transcript, participant_id, action.kind, marker, action.payload
            )
        if reason:
            logger.warning("action de %s ignorée : %s", participant_id, reason)
        return reason is None

    def _produce(self) -> bool:
        """Produit la suite au bout du transcript (conception 4.3), si elle est
        permise : le premier segment d'un LLM qui a reçu la parole, le segment
        suivant, un silence après une locution terminée, un bloc de silence de
        plus."""
        speaker = self._speaker()
        # un LLM a la parole, et rien n'est en cours de génération
        generation_due = speaker in self._speculative and self._generation is None
        if speaker is not None and self._floor.locution is None:
            # parole accordée, pas encore prise
            if generation_due:
                self._request_generation(speaker)
            return generation_due
        if not len(self._transcript):
            return False
        last = self._transcript.event(len(self._transcript) - 1)
        if last.type not in (EventType.LOCUTION, EventType.SILENCE):
            # un aparté commence et finit par un silence (spec I.8) : c'est la
            # structure, pas de l'anticipation
            self._open_silence(self._content_visibility())
            return True
        if not self._anticipation_policy.should_produce(self._transcript, self._anticipation):
            return False
        if last.end is not None:
            # terminé, et personne n'a la parole : un silence commence
            self._open_silence(self._content_visibility())
            return True
        if last.type is EventType.SILENCE:
            self._writer.extend_silence(self._config.silence_block)
            return True
        if generation_due:  # la locution LLM en cours se poursuit
            self._request_generation(speaker)
        return generation_due

    def _request_generation(self, participant_id: str) -> None:
        request_id = self._new_id()
        self._generation = (request_id, participant_id)
        self._outbox.append(Generate(request_id, participant_id))

    def _on_segment(self, request_id: int, segment: LlmSegment) -> None:
        """Un segment généré : il ouvre la locution du LLM qui a reçu la
        parole, ou prolonge la sienne (spec III.1)."""
        if self._generation is None or self._generation[0] != request_id:
            return  # réponse à une demande annulée
        participant_id = self._generation[1]
        self._generation = None
        if self._speaker() != participant_id:
            return
        text = segment.text
        if not text.strip() and not segment.final:
            logger.warning("segment vide non final de %s : fin de locution", participant_id)
        if text.strip():
            self._speak(text)
        if segment.final or not text.strip():
            # un premier segment vide : le participant renonce
            self._end_floor(EndCause.STOP_SPEAKING)

    def _speak(self, text: str) -> None:
        """Un morceau de texte du locuteur : il ouvre sa locution, ou la
        prolonge."""
        floor = self._floor
        if floor.locution is None:
            self._writer.add_locution(floor.participant_id, self._content_visibility())
            floor.locution = len(self._transcript) - 1
            self._writer.extend_locution(text.lstrip())
        else:
            self._writer.extend_locution(text if text.startswith(" ") else " " + text)

    def _open_silence(self, visibility: frozenset[str] | None) -> None:
        """Ouvre un silence d'un bloc : X ticks, son tick d'ouverture compris
        (conception 4.3)."""
        self._writer.add_silence(self._config.silence_block - 1, visibility)

    def _end_floor(self, cause: EndCause) -> None:
        """La fin de parole signalée par le locuteur : sa locution, la
        dernière, reçoit sa fin ; s'il n'avait encore rien dit, la parole est
        rendue."""
        floor = self._floor
        if floor.locution is None:
            self._floors[-1] = _Floor(None, floor.since)
        else:
            self._end_last_event(cause, floor.participant_id)

    def _end_last_event(self, cause: EndCause, author: str) -> None:
        """Fixe la fin du dernier événement (spec I.2). La voie réactive la
        reçoit avec son dernier tick ; s'il est déjà diffusé, tout de
        suite."""
        end = self._writer.end_event(cause, author)
        if self._end_marker() == self._transcript.present:
            event = self._transcript.event(len(self._transcript) - 1)
            self._send_heard(end_operation(end), event.visibility)

    # --- Actions et coupures -------------------------------------------------

    def _act(
        self,
        frontier: Marker,
        insertions: Sequence[tuple[str, Action]],
        cut: _Cut | None = None,
    ) -> None:
        """Matérialise des actions à une frontière (conception 4.4) : coupure
        à la frontière, mise en conformité avec l'état déclaré des humains,
        annotations des insertions LLM, puis l'effet de l'action de coupure
        éventuelle. Sans action de coupure, ce que la troncature a jeté sans
        le remettre en cause est remis après les annotations (`_restore`) ;
        avec une action de coupure anticipée, le texte humain qu'elle jette
        est gardé (`_hold`)."""
        rest = self._human_rest(frontier)
        if cut is not None:
            self._hold(frontier, rest)
        self._cut(frontier)
        self._conform()
        for author, action in insertions:
            self._annotate(author, INSERTIONS[action])
        if cut is None:
            self._restore(frontier, rest)
            return
        last = self._transcript.event(len(self._transcript) - 1)
        if last.type in (EventType.LOCUTION, EventType.SILENCE) and last.end is None:
            # la coupure termine l'événement ; une locution achevée et gardée
            # entière garde sa fin naturelle (cas 4 de moteur-cas)
            self._end_last_event(EndCause(cut.action.value), cut.author)
        if cut.action is Action.TAKE_FLOOR:
            self._push_floor(_Floor(cut.author, frontier))
            if cut.author in self._reactive:
                self._send(cut.author, EngineMessage(EngineMessageType.HAS_FLOOR, None))
        elif cut.action in ASIDE_EVENTS:
            # un aparté commence sans locuteur, et à sa fin personne n'a la
            # parole (spec I.8) ; la production ouvre le silence qui suit
            self._writer.add_aside_event(ASIDE_EVENTS[cut.action], cut.payload)
            self._push_floor(_Floor(None, frontier, aside=cut))

    def _hold(self, frontier: Marker, rest: _HumanRest | None) -> None:
        """Une coupure anticipée retire la parole à un humain : garde ce qu'il
        a transmis au-delà de la frontière, et ce qu'il transmettra tant que
        la coupure n'est pas entendue (spec I.3). Rien à garder pour une
        coupure au présent, ni pour une locution achevée et gardée
        entière."""
        floor = self._floor
        if (
            floor is None
            or floor.participant_id not in self._reactive
            or floor.locution != frontier.event_index
            or frontier <= self._transcript.present
        ):
            return
        end = _natural_end(self._transcript.event(floor.locution).end)
        if rest is not None or end is None:
            floor.held = _Held(rest, end)

    def _restore(self, frontier: Marker, rest: _HumanRest | None) -> None:
        """Après une troncature sans action de coupure, remet ce qu'elle a
        jeté sans le remettre en cause (spec I.3) : la fin du texte humain
        au-delà de la frontière, avec ce qui en était gardé depuis une
        coupure anticipée que la troncature a jetée, et sa fin naturelle ;
        l'événement d'un aparté déclenché à la frontière même."""
        floor = self._floor
        held = floor.held if floor is not None else None
        end = _natural_end(rest.end) if rest is not None else None
        if rest is not None:
            self._writer.extend_locution_canonical(rest.text, rest.cuts)
        if held is not None:
            floor.held = None
            if held.rest is not None:
                self._writer.extend_locution_canonical(held.rest.text, held.rest.cuts)
            for chunk in held.chunks:
                self._speak(chunk)
            end = held.end
        if end is not None:  # le locuteur avait déjà signalé sa fin
            self._end_last_event(end, self._transcript.event(len(self._transcript) - 1).speaker)
        if floor is not None and floor.aside is not None and floor.since == frontier:
            # les actions d'une même frontière sont indépendantes (spec I.3)
            self._writer.add_aside_event(ASIDE_EVENTS[floor.aside.action], floor.aside.payload)

    def _push_floor(self, floor: _Floor) -> None:
        """Empile une parole ; oublie celles qu'aucune troncature ne rendra
        plus — celles que suit une parole prise au présent ou avant."""
        present = self._transcript.present
        while len(self._floors) >= 2 and self._floors[1].since <= present:
            del self._floors[0]
        self._floors.append(floor)

    def _held_of(self, participant_id: str) -> _Held | None:
        """Ce qui est gardé pour un humain à qui une coupure anticipée, pas
        encore entendue, a retiré la parole."""
        present = self._transcript.present
        for floor, following in zip(self._floors, self._floors[1:]):
            if (
                floor.participant_id == participant_id
                and floor.held is not None
                and following.since > present
            ):
                return floor.held
        return None

    def _conform(self) -> None:
        """Met la fin du transcript en conformité avec l'état déclaré des
        humains (spec II.1) : pour chaque axe qui diffère, retire
        l'annotation de la dernière frontière qui l'a basculé si elle n'est
        pas encore entendue, l'inscrit sinon."""
        last = len(self._transcript) - 1
        end = self._end_marker()
        heard = end <= self._transcript.present
        for participant_id, declared in self._declared.items():
            if is_frozen(self._transcript, participant_id, end):
                continue  # un absent est gelé : il ne peut pas agir
            for axis, clearing in AXES.items():
                wanted = axis in declared
                if wanted == (participant_id in inscribed(self._transcript.state, axis)):
                    continue
                toggled = clearing if wanted else axis
                if not heard and self._annotated_at_end(last, participant_id, toggled):
                    self._writer.remove_annotation(toggled, participant_id)
                else:
                    self._annotate(participant_id, axis if wanted else clearing)

    def _annotated_at_end(self, event_index: int, author: str, type: AnnotationType) -> bool:
        event = self._transcript.event(event_index)
        return any(
            annotation.type is type and annotation.author == author
            for annotation in event.annotations.get(event.duration_ticks - 1, [])
        )

    def _annotate(self, author: str, type: AnnotationType) -> None:
        """Inscrit une annotation à la fin du transcript ; au présent, la voie
        réactive la reçoit tout de suite."""
        event = self._transcript.event(len(self._transcript) - 1)
        visibility = annotation_visibility(self._transcript, author, type, event)
        annotation = self._writer.add_annotation(type, author, visibility)
        if self._end_marker() == self._transcript.present:
            # le tick qu'elle ferme est déjà diffusé : la voie réactive la
            # reçoit tout de suite
            self._send_heard(annotation_operation(annotation), annotation.visibility)

    def _send_heard(self, operation: ReplicaOperation, visibility: frozenset[str]) -> None:
        """Envoie aux participants réactifs qui la perçoivent une opération qui
        porte sur ce qu'ils ont déjà entendu."""
        for participant_id in self._reactive:
            if participant_id in visibility:
                self._send(participant_id, EngineMessage(EngineMessageType.OPERATION, operation))

    def _human_rest(self, frontier: Marker) -> _HumanRest | None:
        """La fin du texte humain qui contient la frontière, au-delà d'elle.
        Une locution humaine ne commence jamais à la frontière d'une action :
        elle commence au présent, qui est alors nommé à son début
        (conception 2.7), et la frontière d'une action est au présent ou
        après."""
        if frontier.event_index < 0:
            return None
        event = self._transcript.event(frontier.event_index)
        boundary = frontier.boundary
        if (
            boundary >= event.duration_ticks
            or event.type is not EventType.LOCUTION
            or event.speaker not in self._reactive
        ):
            return None
        base = event.cuts[boundary - 1]
        cuts = tuple(c - base for c in event.cuts[boundary:])
        return _HumanRest(event.text[base:], cuts, event.end)

    def _cut(self, marker: Marker) -> None:
        """Remet en cause tout ce qui suit le marqueur (spec I.3) : troncature,
        demandes en cours annulées ou raccourcies, marqueur d'anticipation
        ramené au plus tard au marqueur, et la parole remise à jour (voir
        `_cut_floor`)."""
        event_index = marker.event_index
        truncated = event_index >= 0 and marker.boundary < self._duration(event_index)
        if truncated or event_index + 1 < len(self._transcript):
            self._writer.truncate(marker)
        self._cancel_requests(marker)
        self._cut_floor(marker)
        kept = marker if event_index < len(self._transcript) else self._end_marker()
        self._anticipation = min(self._anticipation, kept)

    def _cut_floor(self, marker: Marker) -> None:
        """La parole après une coupure au marqueur. Les paroles prises après
        le marqueur, décidées par anticipation, sont jetées : la parole
        revient à celui qui l'avait. À la frontière même, une parole est
        gardée (spec I.3 : les actions d'une même frontière sont
        indépendantes), et sa locution, dépilée, sera régénérée (spec
        III.1). Une locution LLM tronquée perd sa fin (2.4) : sa suite sera
        générée. Une parole humaine commence au présent : la coupure ne
        tombe jamais avant elle."""
        while self._floors and self._floors[-1].since > marker:
            self._floors.pop()
        floor = self._floor
        if (
            floor is not None
            and floor.locution is not None
            and floor.locution >= len(self._transcript)
        ):
            floor.locution = None

    def _cancel_requests(self, marker: Marker) -> None:
        """Les demandes que la coupure au marqueur rend caduques : toute
        génération en cours — la suite d'une locution voit ce qui la
        précède —, et le lot en cours s'il commence au marqueur ou après. Un
        lot qui contient le marqueur est raccourci au marqueur : ses
        réponses restent valables jusque-là (spec III.2, option)."""
        pending = []
        if self._generation is not None:
            pending.append(self._generation[0])
            self._generation = None
        lot = self._lot
        if lot is not None:
            if marker <= Marker(lot.event_index, lot.start):
                pending.extend(lot.waiting)
                self._lot = None
            elif marker < Marker(lot.event_index, lot.end):
                lot.end = marker.boundary
        for request_id in pending:
            self._outbox.append(Cancel(request_id))

    # --- Outils --------------------------------------------------------------

    def _speaker(self) -> str | None:
        """Qui a la parole : celui qui l'a prise, tant que sa locution n'est pas
        terminée."""
        floor = self._floor
        if floor is None:
            return None
        if floor.locution is not None and self._transcript.event(floor.locution).end:
            return None
        return floor.participant_id

    @property
    def _floor(self) -> _Floor | None:
        """L'état courant de la parole : le sommet de la pile."""
        return self._floors[-1] if self._floors else None

    def _content_visibility(self) -> frozenset[str] | None:
        """La visibilité d'un nouveau contenu : les membres de l'aparté en
        cours, sinon tous (`None`)."""
        return self._transcript.state.aside or None

    def _duration(self, event_index: int) -> int:
        return self._transcript.event(event_index).duration_ticks

    def _end_marker(self) -> Marker:
        last = len(self._transcript) - 1
        return Marker(last, self._duration(last)) if last >= 0 else Marker(-1, 0)

    def _send(self, participant_id: str, message: EngineMessage) -> None:
        self._outbox.append(SendToReactive(participant_id, message))

    def _new_id(self) -> int:
        self._last_id += 1
        return self._last_id


#: Les coupures qu'un humain envoie au moteur, au présent (conception 4.2) ;
#: ses fins de parole n'en sont pas : elles ne coupent rien.
_HUMAN_CUTS = frozenset({Action.TAKE_FLOOR, *ASIDE_EVENTS})


def _natural_end(end: EventEnd | None) -> EndCause | None:
    """La cause d'une fin signalée par le locuteur lui-même (spec I.2, II.1) ;
    rien pour une fin posée par une coupure."""
    if end is not None and end.cause in (EndCause.STOP_SPEAKING, EndCause.START_SILENCE):
        return end.cause
    return None


def _action_of(message: ParticipantMessage) -> Action | None:
    if message.type is ParticipantMessageType.ACTION:
        return message.data.kind
    return None
