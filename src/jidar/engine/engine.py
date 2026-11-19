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
    Event,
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
from .writer import TranscriptWriter, annotation_operation, tick_operations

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


@dataclass(frozen=True)
class _Candidate:
    """Une action valide d'un participant spéculatif dans un lot."""

    boundary: int
    participant_id: str
    action: Action
    payload: dict = field(default_factory=dict, compare=False)


@dataclass
class _Held:
    """Ce qu'un humain a transmis au-delà d'une coupure anticipée qui lui
    retire la parole, à la frontière `frontier` (spec I.3, conception 4.1) :
    la fin de son texte, les morceaux reçus depuis, et la fin de parole
    qu'il a signalée. Gardé tant que le présent n'a pas atteint la coupure,
    remis si elle est jetée."""

    frontier: Marker
    rest: _HumanRest | None
    end: EndCause | None
    chunks: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Successor:
    """L'événement qu'ouvre la fin d'un événement (spec I.2), tel qu'il faut
    le rouvrir : la locution du preneur — avec son texte s'il est humain,
    vide s'il est LLM, qui la régénère —, l'événement d'aparté et sa charge
    utile, ou le silence qui suit une fin naturelle."""

    type: EventType
    speaker: str | None = None
    rest: _HumanRest | None = None
    payload: dict = field(default_factory=dict)


@dataclass(frozen=True)
class _Decision:
    """La décision inscrite à une frontière qui est la fin d'un événement
    terminé (conception 4.4) : sa fin, et l'événement qu'elle ouvre s'il
    existe déjà."""

    end: EventEnd
    successor: _Successor | None


class Engine:
    """Le moteur (conception 4).

    Machine à états pure : `start()` puis `handle(événement)` renvoient les
    ordres à exécuter (conception 4.6) ; le moteur n'attend jamais et
    n'appelle rien de bloquant.

    - La **partie réactive** tient le présent : elle diffuse le transcript
      tick par tick aux participants réactifs, au rythme de la politique de
      rythme, et traite leurs requêtes, une à une (conception 4.2).
    - La **partie spéculative** tient le marqueur d'anticipation, la
      dernière frontière réglée : elle pose les lots aux participants
      spéculatifs, matérialise leurs actions et produit la suite — silence,
      segment suivant (conception 4.3).

    Un tick n'est diffusé qu'une fois réglée la frontière qui le précède :
    le présent a au plus un tick d'avance sur le marqueur d'anticipation.

    La parole se lit sur le transcript : le locuteur est l'auteur de la
    dernière locution, tant qu'elle n'a pas de fin (conception 4.1). Le
    moteur tient en plus l'état déclaré de chaque humain (`_declared`, spec
    II.1), le texte gardé d'un humain privé de la parole par une coupure
    anticipée (`_held`), et les coupures humaines qui attendent le
    règlement de leur frontière (`_pending`).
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
        self._declared: dict[str, frozenset[AnnotationType]] = {
            participant_id: frozenset() for participant_id in self._reactive
        }
        self._held: dict[str, _Held] = {}
        self._pending: list[_Cut] = []
        self._lot: _Lot | None = None
        self._generation: tuple[int, str] | None = None  # (n° de demande, participant)
        self._wait: int | None = None
        self._last_id = 0

    @property
    def transcript(self) -> Transcript:
        return self._transcript

    @property
    def anticipation(self) -> Marker:
        """Le marqueur d'anticipation : la dernière frontière réglée — elle et
        tout ce qui la précède le sont."""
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
        self._advance()
        commands = list(self._outbox)
        self._outbox.clear()
        return commands

    def _advance(self) -> None:
        """Fait avancer les deux parties tant qu'elles progressent : un seul
        mouvement, pendant lequel aucune requête n'est traitée (conception
        4.6)."""
        while self._speculate() or self._apply_pending() or self._diffuse():
            pass

    # --- Partie réactive -----------------------------------------------------

    def _diffuse(self) -> bool:
        """Diffuse le tick suivant aux participants réactifs (conception 4.2) :
        si aucune attente de rythme n'est en cours et que la frontière qui le
        précède est réglée. Un tick sans durée — un tick d'ouverture, qui
        emporte la fin de l'événement précédent — n'appelle pas d'attente :
        les ticks sans durée qui se suivent partent dans le même
        mouvement."""
        if self._wait is not None:
            return False
        tick = self._next_tick()
        if tick is None or Marker(*tick) > self._anticipation:
            return False
        event_index, index = tick
        self._transcript.commit_to(Marker(event_index, index + 1))
        for participant_id in self._reactive:
            for operation in tick_operations(self._transcript, event_index, index, participant_id):
                self._send(participant_id, EngineMessage(EngineMessageType.OPERATION, operation))
        self._forget_held()
        duration = self._tick_duration(event_index, index)
        if duration > 0:
            self._wait = self._new_id()
            self._outbox.append(Wait(self._wait, duration))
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
        """Les requêtes reçues depuis le dernier relevé, une à une, chacune
        traitée complètement — avec ce qu'elle déclenche — avant la suivante
        (conception 4.2)."""
        for participant_id, message in messages:
            if participant_id not in self._reactive:
                logger.warning("message d'un participant non réactif : %s", participant_id)
                continue
            self._on_message(participant_id, message)
            self._advance()

    def _on_message(self, participant_id: str, message: ParticipantMessage) -> None:
        if message.type is ParticipantMessageType.LOCUTION:
            self._on_text(participant_id, message.data)
            return
        action = message.data.kind
        if action in _HUMAN_CUTS:
            self._on_human_cut(_Cut(participant_id, action, message.data.payload))
        elif action in (Action.STOP_SPEAKING, Action.START_SILENCE):
            self._on_stop(participant_id, EndCause(action.value))
        else:
            self._on_gesture(participant_id, action)

    def _on_human_cut(self, cut: _Cut) -> None:
        """Une coupure humaine (prise de parole, pilotage d'un aparté), au
        présent (conception 4.2). Si la frontière du présent attend encore
        les réponses LLM, elle attend avec elle, sans rien changer au
        transcript."""
        reason = self._human_cut_reason(cut)
        if reason is not None:
            if reason:
                logger.warning("action de %s ignorée : %s", cut.author, reason)
            return
        present = self._transcript.present
        if present > self._anticipation:
            self._pending.append(cut)
            return
        self._act(present, (), cut)

    def _human_cut_reason(self, cut: _Cut) -> str | None:
        """Pourquoi une coupure humaine est-elle refusée au présent ? `None` si
        elle est valide ; une chaîne vide si elle est sans objet — reprendre
        une parole qu'on a déjà."""
        present = self._transcript.present
        if cut.action is Action.TAKE_FLOOR:
            if (
                self._speaker() == cut.author
                or cut.author in self._held
                or any(pending.author == cut.author for pending in self._pending)
            ):
                return ""
            if is_frozen(self._transcript, cut.author, present):
                return "participant gelé par un aparté"
            return None
        return invalid_reason(self._transcript, cut.author, cut.action, present, cut.payload)

    def _apply_pending(self) -> bool:
        """Applique les coupures humaines en attente, une fois leur frontière
        — le présent — réglée : l'`ArbitrationPolicy` départage plusieurs
        humains (conception 4.2)."""
        if not self._pending or self._transcript.present > self._anticipation:
            return False
        cuts, self._pending = self._pending, []
        author = self._arbitrate(sorted({cut.author for cut in cuts}))
        cut = next(cut for cut in cuts if cut.author == author)
        reason = self._human_cut_reason(cut)
        if reason:
            logger.warning("action de %s ignorée : %s", cut.author, reason)
        elif reason is None:
            self._act(self._transcript.present, (), cut)
        return True

    def _arbitrate(self, candidates: Sequence[str]) -> str:
        """Départage des participants (spec I.6) ; la politique n'est consultée
        que s'il y a bien plusieurs candidats."""
        if len(candidates) == 1:
            return candidates[0]
        return self._arbitration.choose(candidates, self._transcript)

    def _on_text(self, participant_id: str, text: str) -> None:
        """Un morceau de texte humain : il prolonge la locution de son auteur,
        ou est gardé derrière une coupure anticipée (conception 4.2)."""
        if not text.strip():
            return
        if self._speaker() == participant_id:
            self._speak(text)
            return
        held = self._held.get(participant_id)
        if held is not None and held.end is None:
            held.chunks.append(text)
            return
        # normal : un humain qui a perdu la parole peut encore taper (spec II.1)
        logger.info("texte hors tour ignoré : %s", participant_id)

    def _on_stop(self, participant_id: str, cause: EndCause) -> None:
        """La fin de parole humaine (spec II.1) : la locution se termine à la
        fin du texte transmis — sans texte s'il n'a rien transmis —, achevée
        (`stop_speaking`) ou non (`start_silence`, sur inactivité)."""
        if self._speaker() == participant_id:
            self._end_last_event(cause, participant_id)
            return
        held = self._held.get(participant_id)
        if held is not None and held.end is None:
            held.end = cause
            return
        logger.info("fin de parole hors tour ignorée : %s", participant_id)

    def _on_gesture(self, participant_id: str, action: Action) -> None:
        """Un geste humain (spec II.1) : il modifie l'état déclaré, que le
        transcript inscrit à la première frontière permise — après l'aparté
        pour un absent."""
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
        event = self._transcript.event(present.event_index)
        boundary = max(present.boundary, 1)  # après le tick d'ouverture
        if event.type is EventType.LOCUTION:
            boundary = next_word_boundary(event, boundary)
        return Marker(present.event_index, boundary)

    def _forget_held(self) -> None:
        """Le texte gardé derrière une coupure que le présent a dépassée est
        jeté : la coupure est diffusée (conception 4.1)."""
        present = self._transcript.present
        for participant_id, held in list(self._held.items()):
            if held.frontier < present:
                del self._held[participant_id]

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
        permise : le segment suivant d'un LLM qui parle — le premier sans
        attendre la politique —, un silence après une locution terminée par
        son locuteur, un bloc de silence de plus."""
        last = self._transcript.event(len(self._transcript) - 1)
        if last.type is EventType.LOCUTION and last.end is None:
            if last.speaker not in self._speculative or self._generation is not None:
                return False  # un humain parle : on attend son texte
            if last.text and not self._anticipation_policy.should_produce(
                self._transcript, self._anticipation
            ):
                return False
            self._request_generation(last.speaker)
            return True
        if last.type not in (EventType.LOCUTION, EventType.SILENCE):
            # le silence qui suit un événement d'aparté est créé avec lui
            # (conception 4.4)
            raise RuntimeError(f"événement d'aparté sans silence à la fin : {last.type}")
        if not self._anticipation_policy.should_produce(self._transcript, self._anticipation):
            return False
        if last.end is not None:
            # terminée par son locuteur, et personne n'a la parole
            self._open_silence(self._content_visibility())
        else:
            self._writer.extend_silence(self._config.silence_block)
        return True

    def _request_generation(self, participant_id: str) -> None:
        request_id = self._new_id()
        self._generation = (request_id, participant_id)
        self._outbox.append(Generate(request_id, participant_id))

    def _on_segment(self, request_id: int, segment: LlmSegment) -> None:
        """Un segment généré : il prolonge la locution du LLM qui parle (spec
        III.1) ; le dernier la termine — un premier segment vide et final la
        termine sans texte."""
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
            self._end_last_event(EndCause.STOP_SPEAKING, participant_id)

    def _speak(self, text: str) -> None:
        """Un morceau de texte du locuteur : il prolonge sa locution, la
        dernière."""
        last = self._transcript.event(len(self._transcript) - 1)
        if last.text:
            self._writer.extend_locution(text if text.startswith(" ") else " " + text)
        else:
            self._writer.extend_locution(text.lstrip())

    def _open_silence(self, visibility: frozenset[str] | None) -> None:
        """Ouvre un silence d'un bloc : X ticks, son tick d'ouverture compris
        (conception 4.3)."""
        self._writer.add_silence(self._config.silence_block - 1, visibility)

    def _open_aside_silence(self) -> None:
        """Le silence qui suit un événement d'aparté, créé avec lui
        (conception 4.4) : son ouverture d'abord, où la mise en conformité
        inscrit les gestes de ceux que l'aparté vient de dégeler, puis un
        bloc."""
        self._writer.add_silence(0, self._content_visibility())
        self._conform()
        self._writer.extend_silence(self._config.silence_block - 1)

    def _end_last_event(self, cause: EndCause, author: str) -> None:
        """Fixe la fin du dernier événement (spec I.2). La voie réactive la
        reçoit avec le tick d'ouverture de l'événement suivant (spec I.3)."""
        self._writer.end_event(cause, author)

    # --- Actions et coupures -------------------------------------------------

    def _act(
        self,
        frontier: Marker,
        insertions: Sequence[tuple[str, Action]],
        cut: _Cut | None = None,
    ) -> None:
        """Matérialise des actions à une frontière (conception 4.4) : ce qui y
        est déjà décidé et ce qu'une insertion ne jette pas sont notés ;
        troncature ; mise en conformité avec l'état déclaré des humains ;
        annotations des insertions LLM ; puis la coupure retenue — arbitrée
        contre la décision déjà inscrite à cette frontière —, ou, sans
        coupure, la restauration de ce qui a été jeté sans être remis en
        cause."""
        decision = self._decision(frontier)
        rest = self._human_rest(frontier)
        if cut is not None and decision is not None and not self._prevails(cut, decision):
            cut = None
        if cut is not None:
            self._hold(frontier, rest)
        self._cut(frontier)
        self._conform()
        for author, action in insertions:
            self._annotate(author, INSERTIONS[action])
        if cut is None:
            if decision is not None:
                self._reopen(frontier, decision)
            else:
                self._restore(frontier, rest)
            return
        last = self._transcript.event(len(self._transcript) - 1)
        if last.type in (EventType.LOCUTION, EventType.SILENCE):
            if last.end is not None:
                self._writer.remove_end()  # une fin pas encore diffusée cède à la coupure
            self._end_last_event(EndCause(cut.action.value), cut.author)
        self._open_after(cut)

    def _open_after(self, cut: _Cut) -> None:
        """Ouvre ce qui suit une coupure (spec I.2) : la locution du preneur,
        vide — un LLM est aussitôt prié de la remplir —, l'événement d'aparté
        et son silence, ou le silence d'un LLM qui s'interrompt."""
        if cut.action is Action.TAKE_FLOOR:
            self._writer.add_locution(cut.author, self._content_visibility())
            if cut.author in self._reactive:
                self._send(cut.author, EngineMessage(EngineMessageType.HAS_FLOOR, None))
            else:
                self._request_generation(cut.author)
        elif cut.action in ASIDE_EVENTS:
            # un aparté commence sans locuteur, et à sa fin personne n'a la
            # parole (spec I.8)
            self._writer.add_aside_event(ASIDE_EVENTS[cut.action], cut.payload)
            self._open_aside_silence()
        else:
            self._open_silence(self._content_visibility())

    def _decision(self, frontier: Marker) -> _Decision | None:
        """La décision inscrite à la frontière, si c'est la fin d'un
        événement terminé (conception 4.4)."""
        index = frontier.event_index
        if index < 0:
            return None
        event = self._transcript.event(index)
        if event.end is None or frontier.boundary != event.duration_ticks:
            return None
        successor = None
        if index + 1 < len(self._transcript):
            successor = self._successor(self._transcript.event(index + 1))
        return _Decision(event.end, successor)

    def _successor(self, event: Event) -> _Successor:
        match event.type:
            case EventType.LOCUTION:
                rest = None
                if event.speaker in self._reactive:
                    rest = _HumanRest(event.text, event.cuts[1:], event.end)
                return _Successor(EventType.LOCUTION, speaker=event.speaker, rest=rest)
            case EventType.SILENCE:
                return _Successor(EventType.SILENCE)
            case _:
                payload = {k: v for k, v in event.payload.items() if k != "hands_raised"}
                return _Successor(event.type, payload=payload)

    def _prevails(self, cut: _Cut, decision: _Decision) -> bool:
        """La coupure l'emporte-t-elle sur la décision inscrite à sa frontière
        (spec I.6, conception 4.4) ? Commencer un silence cède toujours ; une
        fin naturelle cède à toute autre coupure ; un humain l'emporte sur un
        LLM ; l'`ArbitrationPolicy` départage deux coupures de même nature
        — d'un même auteur, la plus récente l'emporte."""
        old = decision.end
        if cut.action is Action.START_SILENCE:
            return False
        if old.cause in (EndCause.STOP_SPEAKING, EndCause.START_SILENCE):
            return True
        human, was_human = cut.author in self._reactive, old.author in self._reactive
        if human != was_human:
            return human
        return self._arbitrate(sorted({cut.author, old.author})) == cut.author

    def _reopen(self, frontier: Marker, decision: _Decision) -> None:
        """Rétablit, après une troncature à sa frontière, l'événement
        qu'ouvrait la décision : les actions d'une même frontière sont
        indépendantes (spec I.3). La locution d'un LLM est rouverte vide et
        régénérée, l'annotation désormais dans son contexte (spec III.1) ;
        celle d'un humain reprend son texte, et ce qui était gardé derrière
        une coupure anticipée que la troncature a jetée."""
        successor = decision.successor
        if successor is None:
            return
        match successor.type:
            case EventType.LOCUTION:
                self._writer.add_locution(successor.speaker, self._content_visibility())
                if successor.speaker in self._speculative:
                    self._request_generation(successor.speaker)
                else:
                    self._restore(frontier, successor.rest)
            case EventType.SILENCE:
                self._open_silence(self._content_visibility())
            case _:
                self._writer.add_aside_event(successor.type, successor.payload)
                self._open_aside_silence()

    def _hold(self, frontier: Marker, rest: _HumanRest | None) -> None:
        """Une coupure anticipée — au-delà du présent — retire la parole à un
        humain : garde ce qu'il a transmis au-delà de la frontière, sa fin de
        parole, et ce qu'il transmettra tant que le présent n'a pas atteint
        la coupure (spec I.3). Il n'a alors plus la parole au-delà du
        présent : aucune autre coupure anticipée ne peut la lui retirer."""
        if frontier <= self._transcript.present:
            return
        event = self._transcript.event(frontier.event_index)
        if event.type is EventType.LOCUTION and event.speaker in self._reactive:
            self._held[event.speaker] = _Held(frontier, rest, _natural_end(event.end))

    def _restore(self, frontier: Marker, rest: _HumanRest | None) -> None:
        """Après une troncature sans coupure, remet ce qu'elle a jeté sans le
        remettre en cause (spec I.3) : la fin du texte humain au-delà de la
        frontière, puis, si elle a jeté une coupure anticipée qui en privait
        l'humain, ce qui était gardé derrière — ses morceaux, puis sa fin de
        parole."""
        end = _natural_end(rest.end) if rest is not None else None
        if rest is not None and rest.text:
            self._writer.extend_locution_canonical(rest.text, rest.cuts)
        last = self._transcript.event(len(self._transcript) - 1)
        held = self._held.get(last.speaker) if last.type is EventType.LOCUTION else None
        if held is not None and last.end is None and held.frontier > frontier:
            del self._held[last.speaker]
            if held.rest is not None and held.rest.text:
                self._writer.extend_locution_canonical(held.rest.text, held.rest.cuts)
            for chunk in held.chunks:
                self._speak(chunk)
            end = held.end
        if end is not None:
            self._end_last_event(end, last.speaker)

    def _conform(self) -> None:
        """Met la fin du transcript en conformité avec l'état déclaré des
        humains (spec II.1) : pour chaque axe qui diffère, retire
        l'annotation de la dernière frontière qui l'a basculé si le présent
        n'a pas atteint cette frontière, l'inscrit sinon."""
        last = len(self._transcript) - 1
        end = self._end_marker()
        reached = end <= self._transcript.present
        for participant_id, declared in self._declared.items():
            if is_frozen(self._transcript, participant_id, end):
                continue  # un absent est gelé : il ne peut pas agir
            for axis, clearing in AXES.items():
                wanted = axis in declared
                if wanted == (participant_id in inscribed(self._transcript.state, axis)):
                    continue
                toggled = clearing if wanted else axis
                if not reached and self._annotated_at_end(last, participant_id, toggled):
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
            self._send_diffused(annotation_operation(annotation), annotation.visibility)

    def _send_diffused(self, operation: ReplicaOperation, visibility: frozenset[str]) -> None:
        """Envoie aux participants réactifs qui la perçoivent une opération qui
        porte sur ce qui leur est déjà diffusé."""
        for participant_id in self._reactive:
            if participant_id in visibility:
                self._send(participant_id, EngineMessage(EngineMessageType.OPERATION, operation))

    def _human_rest(self, frontier: Marker) -> _HumanRest | None:
        """La fin du texte humain qui contient la frontière, au-delà d'elle,
        et la fin de la locution. La frontière d'une action n'est jamais la
        frontière 0 d'un événement : son tick d'ouverture la précède."""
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
        ramené au plus tard au marqueur. Tronquer à la fin d'un événement
        terminé garde sa fin (conception 4.4)."""
        event_index = marker.event_index
        truncated = event_index >= 0 and marker.boundary < self._duration(event_index)
        if truncated or event_index + 1 < len(self._transcript):
            self._writer.truncate(marker)
        self._cancel_requests(marker)
        kept = marker if event_index < len(self._transcript) else self._end_marker()
        self._anticipation = min(self._anticipation, kept)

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
        """Qui a la parole : l'auteur de la dernière locution, tant qu'elle n'a
        pas de fin (conception 4.1)."""
        if not len(self._transcript):
            return None
        last = self._transcript.event(len(self._transcript) - 1)
        if last.type is EventType.LOCUTION and last.end is None:
            return last.speaker
        return None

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

