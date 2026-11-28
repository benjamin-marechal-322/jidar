"""Le moteur (conception 4) : une machine à états sans entrées-sorties, en
deux parties — la partie réactive tient le présent et diffuse aux humains,
la partie spéculative tient le marqueur d'anticipation et règle le futur
anticipé avec les participants LLM."""

import logging
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import Enum

from jidar.protocol import (
    Action,
    Completion,
    CompletionResult,
    EngineMessage,
    EngineMessageType,
    InOrder,
    Interruption,
    LlmSegment,
    ParticipantMessage,
    ParticipantMessageType,
    ProtocolError,
    RejectReason,
    ReplicaOperation,
    Reply,
    is_valid_seq,
)
from jidar.protocol.history import history_operations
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
    TranscriptCore,
    UniformPacing,
)

from .actions import (
    ASIDE_EVENTS,
    AXES,
    INSERTIONS,
    TOGGLES,
    Refusal,
    gesture_invalid_reason,
    inscribed,
    invalid_reason,
    is_frozen,
    next_word_boundary,
)
from .policies import AnticipationPolicy, ArbitrationPolicy, LeadAnticipation, UniformArbitration
from .requests import RequestBook
from .signals import (
    ApplyToSpeculative,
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
class _Move:
    """L'action d'un participant (spec I.6, I.7) : son auteur, son espèce, et
    sa charge utile (la composition d'un aparté, …)."""

    author: str
    action: Action
    payload: dict = field(default_factory=dict)


@dataclass(frozen=True)
class _Candidate:
    """Une action valide d'un participant spéculatif dans un lot : sa
    frontière et l'action elle-même."""

    boundary: int
    action: _Move


@dataclass
class _Held:
    """Ce qu'un humain a transmis au-delà d'une coupure qui lui retire la
    parole à la frontière `frontier`, et que le présent n'a pas dépassée
    (spec I.3, conception 4.1) : la fin de son texte, les morceaux reçus
    depuis, et la fin de parole qu'il a signalée. Gardé jusqu'à ce que la
    coupure soit diffusée, remis si elle est jetée. Les morceaux sont
    normalisés à leur arrivée, dans le contexte de la locution qu'ils
    prolongeraient : `text`, le texte de la locution avant la coupure, sa
    fin et les morceaux déjà gardés (conception 2.3)."""

    frontier: Marker
    rest: _HumanRest | None
    end: EndCause | None
    text: str
    chunks: list[tuple[str, tuple[int, ...], int]] = field(default_factory=list)
    # (partie canonique, bornes de ses ticks, n° de requête)


@dataclass(frozen=True)
class _Successor:
    """L'événement qu'ouvre une fin inscrite (spec I.2), tel qu'il faut le
    rouvrir : la locution d'un LLM preneur, qui la régénère, l'événement
    d'aparté et sa charge utile, ou le silence qui suit une fin naturelle.
    La locution d'un humain preneur n'est jamais à rouvrir : une coupure
    humaine clôt sa frontière, et sa fin est aussitôt diffusée (conception
    4.2)."""

    type: EventType
    speaker: str | None = None
    payload: dict = field(default_factory=dict)


@dataclass(frozen=True)
class _InscribedEnd:
    """La fin inscrite à une frontière (conception 4.4) : la fin d'un
    événement déjà terminé, et l'événement qu'elle ouvre s'il existe
    déjà."""

    end: EventEnd
    successor: _Successor | None


class _Verdict(Enum):
    """L'issue de l'examen d'une coupure humaine au présent (conception
    4.2)."""

    APPLY = "apply"  # elle prend effet et clôt la frontière
    DEFER = "defer"  # une coupure LLM plus prioritaire passe d'abord
    DONE = "done"  # refusée, ou sans objet : la requête suivante est traitée


class Engine:
    """Le moteur (conception 4).

    Machine à états pure : `start()` puis `handle(événement)` renvoient les
    ordres à exécuter (conception 4.6) ; le moteur n'attend jamais et
    n'appelle rien de bloquant.

    - La **partie réactive** tient le présent : elle diffuse le transcript
      tick par tick aux participants réactifs, au rythme de la politique de
      rythme, et traite leurs requêtes à la frontière du présent, une à une
      (conception 4.2).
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
    que le présent n'a pas dépassée (`_held`), et la file des requêtes humaines, traitées à la
    frontière du présent une fois celle-ci résolue (`_queue`).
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
        past: TranscriptCore | None = None,
        present: Marker | None = None,
    ):
        """`past` : le passé d'une partie reprise (conception 4.7), que
        `start` charge au lieu d'ouvrir la partie ; `present` : son présent,
        sa fin par défaut — avant elle, ce qui le suit est du futur
        anticipé (la fin du mot en cours)."""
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
        self._queue: deque[tuple[str, ParticipantMessage]] = deque()
        self._incoming = {participant_id: InOrder() for participant_id in self._reactive}
        self._sent = dict.fromkeys(self._reactive, 0)  # dernier n° envoyé à chacun
        self._book = RequestBook(self._send)
        self._closed: Marker | None = None  # frontière close par une coupure humaine
        self._lot: _Lot | None = None
        self._generation: tuple[int, str] | None = None  # (n° de demande, participant)
        # une demande de génération part après les demandes du même mouvement
        self._deferred: list[Generate] = []
        self._wait: int | None = None
        self._last_id = 0
        self._past = past
        self._past_present = present

    @property
    def transcript(self) -> Transcript:
        return self._transcript

    @property
    def reactive_ids(self) -> tuple[str, ...]:
        """Les participants réactifs (humains), que les pilotes relient."""
        return self._reactive

    @property
    def speculative_ids(self) -> tuple[str, ...]:
        """Les participants spéculatifs (LLM), que les pilotes font jouer."""
        return self._speculative

    @property
    def anticipation(self) -> Marker:
        """Le marqueur d'anticipation : la dernière frontière réglée — elle et
        tout ce qui la précède le sont."""
        return self._anticipation

    def start(self) -> list[Command]:
        """Ouvre la partie (conception 4.1) : le silence d'ouverture, le présent
        et le marqueur d'anticipation à (0, 0) ; ou la reprend, s'il y a un
        passé (`_resume`)."""
        if len(self._transcript):
            raise RuntimeError("la partie est déjà ouverte")
        if self._past is not None:
            self._resume(self._past)
            return self._flush()
        self._open_silence()
        self._transcript.commit_to(Marker(0, 0))
        self._anticipation = Marker(0, 0)
        return self._flush()

    def _resume(self, past: TranscriptCore) -> None:
        """Reprend une partie (conception 4.7) : le passé devient le
        transcript, diffusé jusqu'au présent donné — sa fin par défaut ; ce
        qui le suit, la fin du mot en cours, est du futur anticipé —, aucune
        demande en cours. Chaque participant reçoit l'histoire qu'il voit
        (`history_operations`), un humain jusqu'au présent, un LLM futur
        anticipé compris ; l'état déclaré
        d'un humain est celui que le transcript inscrit. Le dernier
        événement est une locution ou un silence en cours : la partie
        continue de là — le LLM qui parle poursuit sa locution, un humain la
        sienne. La dernière frontière n'est pas réglée : le marqueur
        d'anticipation est un tick avant le présent, et le premier lot
        demande aux LLM ce qu'ils y font (spec III.2) — les requêtes
        humaines à cette frontière attendent leurs réponses, la suite d'une
        locution LLM aussi."""
        last = past.event(len(past) - 1) if len(past) else None
        if last is None or last.type not in (EventType.LOCUTION, EventType.SILENCE) or last.end:
            raise ValueError("le passé d'une partie reprise finit par une locution ou un "
                             "silence en cours")
        self._transcript.load(past, self._past_present)
        present = self._transcript.present
        diffused = self._transcript.core_until(present)
        for participant_id in self._reactive:
            for operation in history_operations(diffused, participant_id):
                self._send(participant_id, EngineMessageType.OPERATION, operation)
        for participant_id in self._speculative:
            for operation in history_operations(self._transcript, participant_id):
                self._outbox.append(ApplyToSpeculative(participant_id, operation))
        state = self._transcript.state_at(present)
        for participant_id in self._reactive:
            self._declared[participant_id] = frozenset(
                axis for axis in AXES if participant_id in inscribed(state, axis))
        self._anticipation = Marker(present.event_index, present.boundary - 1)

    def handle(self, signal: Input) -> list[Command]:
        """Traite un événement et renvoie les ordres à exécuter. La partie doit
        être ouverte (`start`)."""
        if not len(self._transcript):
            raise RuntimeError("la partie n'est pas ouverte : appeler start() d'abord")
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
        """Les ordres d'un mouvement. Une demande de génération part en
        dernier : un LLM traite ses demandes l'une après l'autre, et celle
        sur l'ouverture de sa locution règle la frontière 1 ; derrière sa
        génération, elle ferait attendre un humain qui veut le couper avant
        son premier mot (moteur-cas, cas 12)."""
        self._advance()
        commands = [*self._outbox, *self._deferred]
        self._outbox.clear()
        self._deferred.clear()
        return commands

    def _advance(self) -> None:
        """Fait avancer les deux parties tant qu'elles progressent : un seul
        mouvement, pendant lequel aucune requête n'est traitée (conception
        4.6)."""
        while self._speculate() or self._serve() or self._diffuse():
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
                self._send(participant_id, EngineMessageType.OPERATION, operation)
        for annotation in self._transcript.event(event_index).annotations.get(index, []):
            self._book.annotation_diffused(annotation.author, annotation.type)
        self._forget_held()
        self._book.present_moved(self._transcript)
        duration = self.tick_duration(event_index, index)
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

    def tick_duration(self, event_index: int, index: int) -> float:
        """La durée d'un tick du transcript : rien pour un tick d'ouverture
        (spec I.3), la politique de rythme pour un tick de texte, le pas du
        silence."""
        event = self._transcript.event(event_index)
        if index == 0:
            return 0.0
        if event.type is EventType.LOCUTION:
            return self._pacing.tick_duration(index, event.ticks)
        return SILENCE_TICK_DURATION

    def _on_messages(self, messages: Sequence[tuple[str, ParticipantMessage]]) -> None:
        """Les requêtes reçues, remises dans l'ordre de leurs numéros
        (conception 3.4) : mises en file, elles sont traitées à la frontière
        du présent une fois celle-ci résolue (conception 4.2). Un message
        sans numéro valable reçoit une erreur ; un doublon, les réponses déjà
        envoyées à sa requête."""
        for participant_id, message in messages:
            if participant_id not in self._reactive:
                logger.warning("message d'un participant non réactif : %s", participant_id)
                continue
            if not is_valid_seq(message.seq):
                error = ProtocolError("numéro de message manquant ou invalide", message.seq)
                self._send(participant_id, EngineMessageType.ERROR, error)
                continue
            ready = self._incoming[participant_id].push(message.seq, message)
            if ready is None:
                for reply in self._book.resend(participant_id, message.seq):
                    self._outbox.append(SendToReactive(participant_id, reply))
                continue
            self._queue.extend((participant_id, request) for request in ready)

    def _resolved(self) -> bool:
        """La frontière du présent est-elle résolue (conception 4.2) : aucune
        attente de rythme en cours, et les actions LLM y sont connues ? Une
        frontière close par une coupure ne reçoit plus de requête, ni la fin
        d'un événement d'aparté : aucune requête n'est traitée entre deux
        ticks sans durée qui se suivent — ici, l'ouverture de l'événement
        d'aparté et celle du silence qui le suit (conception 4.2)."""
        present = self._transcript.present
        if self._wait is not None or present > self._anticipation or present == self._closed:
            return False
        event = self._transcript.event(present.event_index)
        return event.type in (EventType.LOCUTION, EventType.SILENCE)

    def _serve(self) -> bool:
        """Traite les requêtes en file à la frontière du présent, une à une
        (spec II.5, conception 4.2) : texte, fin de parole et geste, puis la
        suivante ; une coupure humaine clôt la frontière. Les gestes sont
        inscrits ensemble, avant la coupure."""
        if not self._queue or not self._resolved():
            return False
        present = self._transcript.present
        gestures = False
        cut = None
        while self._queue and cut is None:
            participant_id, message = self._queue[0]
            seq = message.seq
            if message.type is ParticipantMessageType.LOCUTION:
                self._queue.popleft()
                self._on_text(participant_id, seq, message.data)
                continue
            action = message.data.kind
            if action not in _HUMAN_CUTS:
                self._queue.popleft()
                if action in (Action.STOP_SPEAKING, Action.START_SILENCE):
                    self._on_stop(participant_id, seq, EndCause(action.value))
                else:
                    gestures |= self._on_gesture(participant_id, seq, action)
                continue
            candidate = _Move(participant_id, action, message.data.payload)
            match self._examine(candidate, seq):
                case _Verdict.DEFER:
                    # une coupure LLM plus prioritaire a lieu d'abord : la
                    # coupure humaine reste en tête de file (spec I.6)
                    self._closed = present
                    break
                case _Verdict.APPLY:
                    self._queue.popleft()
                    cut, cut_seq = candidate, seq
                case _Verdict.DONE:
                    self._queue.popleft()
        if cut is not None:
            self._closed = present
            self._act(present, (), cut)
            self._book.cut(cut.author, cut_seq, present.event_index)
        elif gestures:
            frontier = self._conformity_frontier()
            if frontier is not None:
                self._act(frontier, ())
        return True

    def _examine(self, cut: _Move, seq: int) -> _Verdict:
        """Examine la coupure humaine n° `seq` au présent (conception 4.2) :
        irrecevable ; une prise de parole qui annule la fin de parole de son
        auteur, recevable et achevée aussitôt ; reportée sans réponse
        derrière une coupure LLM plus prioritaire (spec I.6) ; ou recevable,
        à appliquer. Un absent est refusé d'emblée, même si une action
        d'aparté à cette frontière l'ajoute ou y met fin (spec II.1)."""
        present = self._transcript.present
        refusal = None
        if cut.action is Action.TAKE_FLOOR:
            if self._still_speaking(cut.author):
                refusal = Refusal(RejectReason.ALREADY_SPEAKING, "il a déjà la parole")
            elif self._cancel_end(cut.author):
                self._book.accept(cut.author, seq)
                self._book.complete(cut.author, seq, Completion(CompletionResult.DONE))
                return _Verdict.DONE
            elif is_frozen(self._transcript, cut.author, present):
                refusal = Refusal(RejectReason.FROZEN, "participant gelé par un aparté")
        else:
            refusal = invalid_reason(self._transcript, cut.author, cut.action, present, cut.payload)
        if refusal is not None:
            self._book.reject(cut.author, seq, refusal)
            return _Verdict.DONE
        inscribed = self._inscribed_end(present)
        if inscribed is not None and self._end_priority(inscribed.end) > _PRIORITY[cut.action]:
            return _Verdict.DEFER
        self._book.accept(cut.author, seq)
        return _Verdict.APPLY

    def _still_speaking(self, author: str) -> bool:
        """Vrai si l'humain `author` a encore la parole au présent
        (conception 4.2) : il est le locuteur, ou une coupure la lui retire
        que le présent n'a pas dépassée, et il n'a pas terminé sa locution."""
        held = self._held.get(author)
        return self._speaker() == author or (held is not None and held.end is None)

    def _cancel_end(self, author: str) -> bool:
        """Une prise de parole d'un humain dont la fin de parole n'est pas
        encore diffusée l'annule : sa locution continue (spec II.1). Elle
        ne coupe rien. Renvoie vrai si une fin a été annulée."""
        held = self._held.get(author)
        if held is not None and held.end is not None:
            held.end = None
            self._book.end_cancelled(author)
            return True
        index = self._transcript.present.event_index
        event = self._transcript.event(index)
        if (
            event.type is not EventType.LOCUTION
            or event.speaker != author
            or _natural_end(event.end) is None
        ):
            return False
        # la fin n'est pas diffusée : le présent est dans la locution ; ce qui
        # la suit — le silence qu'ouvrait la fin — est jeté
        self._cut(Marker(index, event.duration_ticks))
        self._writer.remove_end()
        self._book.end_cancelled(author)
        return True

    def _arbitrate(self, candidates: Sequence[str]) -> str:
        """Départage des participants (spec I.6) ; la politique n'est consultée
        que s'il y a bien plusieurs candidats."""
        if len(candidates) == 1:
            return candidates[0]
        return self._arbitration.choose(candidates, self._transcript)

    def _on_text(self, participant_id: str, seq: int, text: str) -> None:
        """Le texte humain n° `seq` : il prolonge la locution de son auteur, ou
        est gardé derrière une coupure que le présent n'a pas dépassée
        (conception 4.2). Un texte
        vide ou interdit est irrecevable ; un texte hors tour aussi — c'est
        normal : un humain qui a perdu la parole peut encore taper (spec
        II.1)."""
        held = self._held.get(participant_id)
        if self._speaker() == participant_id:
            try:
                self._speak_tracked(participant_id, seq, text)
            except ValueError as error:
                self._book.reject(participant_id, seq, _invalid_text(error))
            else:
                self._book.accept(participant_id, seq)
        elif held is not None and held.end is None:
            try:
                part, cuts = self._transcript.canonical_part(text, held.text)
            except ValueError as error:
                self._book.reject(participant_id, seq, _invalid_text(error))
                return
            self._book.accept(participant_id, seq)
            held.text += part
            held.chunks.append((part, cuts, seq))
            self._book.text_held(participant_id, seq, len(cuts))
        else:
            refusal = Refusal(RejectReason.NOT_SPEAKING, "il n'a pas la parole")
            self._book.reject(participant_id, seq, refusal)

    def _speak_tracked(
        self, participant_id: str, seq: int, text: str, cuts: tuple[int, ...] | None = None
    ) -> None:
        """Prolonge la locution de l'humain par son texte n° `seq`, et note la
        place de ses ticks pour l'achèvement de la requête (spec II.5). Avec
        `cuts`, le texte est déjà canonique : un texte gardé, remis."""
        index = len(self._transcript) - 1
        first = self._duration(index)
        if cuts is None:
            self._speak(text)
        else:
            self._writer.extend_locution_canonical(text, cuts)
        self._book.text_placed(participant_id, seq, index, first, self._duration(index) - first)

    def _on_stop(self, participant_id: str, seq: int, cause: EndCause) -> None:
        """La fin de parole humaine n° `seq` (spec II.1) : la locution se
        termine à la fin du texte transmis — sans texte s'il n'a rien
        transmis —, achevée (`stop_speaking`) ou non (`start_silence`, sur
        inactivité) ; gardée derrière une coupure que le présent n'a pas
        dépassée."""
        held = self._held.get(participant_id)
        if self._speaker() == participant_id:
            index = len(self._transcript) - 1
            self._end_last_event(cause, participant_id)
        elif held is not None and held.end is None:
            index = held.frontier.event_index
            held.end = cause
        else:
            refusal = Refusal(RejectReason.NOT_SPEAKING, "il n'a pas la parole")
            self._book.reject(participant_id, seq, refusal)
            return
        self._book.accept(participant_id, seq)
        self._book.end(participant_id, seq, index, cause)

    def _on_gesture(self, participant_id: str, seq: int, action: Action) -> bool:
        """Le geste humain n° `seq` (spec II.1) : il modifie l'état déclaré,
        que le transcript inscrit à la fin du traitement de la frontière, à
        la première frontière permise — après l'aparté pour un absent.
        Renvoie vrai si l'état déclaré a changé."""
        declared = self._declared[participant_id]
        refusal = gesture_invalid_reason(self._transcript, participant_id, action, declared)
        if refusal is not None:
            self._book.reject(participant_id, seq, refusal)
            return False
        axis, sets = TOGGLES[action]
        self._declared[participant_id] = declared | {axis} if sets else declared - {axis}
        self._book.accept(participant_id, seq)
        self._book.gesture(participant_id, seq, axis)
        return True

    def _conformity_frontier(self) -> Marker | None:
        """Où inscrire les gestes traités à la frontière du présent (spec
        II.1, conception 4.2) : à la première frontière permise ; pour un
        absent, à la première frontière où il n'est plus gelé, si le
        transcript la porte déjà — sinon, la coupure qui mettra fin à son
        absence l'inscrira. Rien si l'état déclaré y est déjà inscrit : un
        geste qui ne change rien ne remet rien en cause (spec I.3)."""
        frontier = self._gesture_frontier()
        earliest = None
        for participant_id, declared in self._declared.items():
            at = frontier
            if is_frozen(self._transcript, participant_id, frontier):
                at = self._first_unfrozen(participant_id, frontier.event_index)
                if at is None:
                    continue
            state = self._transcript.state_at(at)
            if any((axis in declared) != (participant_id in inscribed(state, axis))
                   for axis in AXES):
                earliest = at if earliest is None else min(earliest, at)
        return earliest

    def _first_unfrozen(self, participant_id: str, after: int) -> Marker | None:
        """La première frontière, après l'événement `after`, où le participant
        n'est plus gelé, ou rien : seul un événement d'aparté (fin, ajout) le
        dégèle, et il est toujours suivi d'un silence — la frontière 1 de ce
        silence (spec I.8)."""
        for index in range(after + 1, len(self._transcript)):
            if not is_frozen(self._transcript, participant_id, Marker(index, 0)):
                return Marker(index, 1)
        return None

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
                self._book.texts_dropped(participant_id, [seq for *_, seq in held.chunks])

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
            _Candidate(action.boundary, _Move(participant_id, action.kind, action.payload))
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
            dict.fromkeys(
                (c.action.author, c.action.action) for c in chosen if c.action.action in INSERTIONS
            )
        )
        frontier = Marker(lot.event_index, boundary)
        self._act(frontier, insertions, self._retained_cut(chosen))
        # le lot est réglé jusqu'à la frontière de l'action : personne n'a agi
        # avant elle
        self._anticipation = frontier

    def _retained_cut(self, chosen: Sequence[_Candidate]) -> _Move | None:
        """La coupure retenue à une frontière (spec I.6) : la plus prioritaire
        — piloter un aparté, puis prendre la parole, puis commencer un
        silence ; à priorité égale, l'`ArbitrationPolicy` départage."""
        cuts = [c.action for c in chosen if c.action.action not in INSERTIONS]
        if not cuts:
            return None
        top = max(_PRIORITY[cut.action] for cut in cuts)
        best = [cut for cut in cuts if _PRIORITY[cut.action] == top]
        author = self._arbitrate(sorted({cut.author for cut in best}))
        return next(cut for cut in best if cut.author == author)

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
            self._open_silence()
        else:
            self._writer.extend_silence(self._config.silence_block)
        return True

    def _request_generation(self, participant_id: str) -> None:
        request_id = self._new_id()
        self._generation = (request_id, participant_id)
        self._deferred.append(Generate(request_id, participant_id))

    def _on_segment(self, request_id: int, segment: LlmSegment) -> None:
        """Un segment généré : il prolonge la locution du LLM qui parle (spec
        III.1) ; le dernier la termine — un segment vide, toujours final, la
        termine sans rien ajouter. Toute coupure annule la génération en
        cours : le segment d'une demande encore valable vient du locuteur."""
        if self._generation is None or self._generation[0] != request_id:
            return  # réponse à une demande annulée
        participant_id = self._generation[1]
        self._generation = None
        if segment.text.strip():
            self._speak(segment.text)
        if segment.final:
            self._end_last_event(EndCause.STOP_SPEAKING, participant_id)

    def _speak(self, text: str) -> None:
        """Un morceau de texte du locuteur : il prolonge sa locution, la
        dernière."""
        last = self._transcript.event(len(self._transcript) - 1)
        if last.text:
            self._writer.extend_locution(text if text.startswith(" ") else " " + text)
        else:
            self._writer.extend_locution(text.lstrip())

    def _open_silence(self) -> None:
        """Ouvre un silence d'un bloc : X ticks, son tick d'ouverture compris
        (conception 4.3)."""
        self._writer.add_silence(self._config.silence_block - 1)

    def _open_aside_silence(self) -> None:
        """Le silence qui suit un événement d'aparté, créé avec lui
        (conception 4.4) : son ouverture d'abord, où la mise en conformité
        inscrit les gestes de ceux que l'aparté vient de dégeler, puis un
        bloc."""
        self._writer.add_silence(0)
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
        cut: _Move | None = None,
    ) -> None:
        """Matérialise des actions à une frontière (conception 4.4) : la fin
        inscrite à cette frontière et ce qu'une insertion ne jette pas sont
        notés ; troncature ; mise en conformité avec l'état déclaré des
        humains ; annotations des insertions LLM ; puis la coupure, ou, sans
        coupure, la remise de ce que la troncature a jeté à tort.

        Une coupure qui arrive ici l'emporte toujours sur la fin inscrite à
        sa frontière (spec I.6) : une fin naturelle cède à toute coupure ;
        une coupure humaine face à une coupure LLM plus prioritaire a été
        reportée avant (`_examine`) ; et deux coupures de même origine ne se
        rencontrent pas — un lot n'est réglé qu'une fois, une coupure humaine
        clôt sa frontière."""
        inscribed = self._inscribed_end(frontier)
        rest = self._human_rest(frontier)
        if cut is not None:
            self._hold(frontier, rest)
        self._cut(frontier)
        self._conform()
        for author, action in insertions:
            self._annotate(author, INSERTIONS[action])
        if cut is None:
            if inscribed is not None:
                self._reopen(inscribed)
            else:
                self._restore(frontier, rest)
            return
        # après la troncature, l'événement coupé — une locution ou un silence —
        # est le dernier
        if self._transcript.event(len(self._transcript) - 1).end is not None:
            self._writer.remove_end()  # une fin pas encore diffusée cède à la coupure
        self._end_last_event(EndCause(cut.action.value), cut.author)
        self._open_after(cut)

    def _open_after(self, cut: _Move) -> None:
        """Ouvre ce qui suit une coupure (spec I.2) : la locution du preneur,
        vide — un LLM est aussitôt prié de la remplir —, l'événement d'aparté
        et son silence, ou le silence d'un LLM qui s'interrompt."""
        if cut.action is Action.TAKE_FLOOR:
            self._writer.add_locution(cut.author)
            if cut.author in self._speculative:
                self._request_generation(cut.author)
        elif cut.action in ASIDE_EVENTS:
            # un aparté commence sans locuteur, et à sa fin personne n'a la
            # parole (spec I.8)
            self._writer.add_aside_event(ASIDE_EVENTS[cut.action], cut.payload)
            self._open_aside_silence()
        else:
            self._open_silence()

    def _inscribed_end(self, frontier: Marker) -> _InscribedEnd | None:
        """La fin inscrite à la frontière, si elle termine un événement déjà
        terminé (conception 4.4)."""
        index = frontier.event_index
        if index < 0:
            return None
        event = self._transcript.event(index)
        if event.end is None or frontier.boundary != event.duration_ticks:
            return None
        successor = None
        if index + 1 < len(self._transcript):
            successor = self._successor(self._transcript.event(index + 1))
        return _InscribedEnd(event.end, successor)

    def _successor(self, event: Event) -> _Successor:
        match event.type:
            case EventType.LOCUTION:
                return _Successor(EventType.LOCUTION, speaker=event.speaker)
            case EventType.SILENCE:
                return _Successor(EventType.SILENCE)
            case _:
                payload = {k: v for k, v in event.payload.items() if k != "hands_raised"}
                return _Successor(event.type, payload=payload)

    def _end_priority(self, end: EventEnd) -> int:
        """La priorité d'une fin inscrite (spec I.6) : celle de la coupure qui
        l'a posée, ou la plus faible pour une fin naturelle — terminer sa
        locution, ou commencer un silence pour un humain, à la fin de son
        texte."""
        if end.cause is EndCause.STOP_SPEAKING or (
            end.cause is EndCause.START_SILENCE and end.author in self._reactive
        ):
            return _NATURAL_END
        return _PRIORITY[Action(end.cause.value)]

    def _reopen(self, inscribed: _InscribedEnd) -> None:
        """Remet, après une troncature à sa frontière, l'événement qu'ouvrait
        la fin inscrite : les actions d'une même frontière sont
        indépendantes (spec I.3). La locution d'un LLM est rouverte vide et
        régénérée, l'annotation désormais dans son contexte (spec III.1)."""
        successor = inscribed.successor
        if successor is None:
            return
        match successor.type:
            case EventType.LOCUTION:
                if successor.speaker not in self._speculative:
                    # inatteignable : voir `_Successor` ; une locution humaine
                    # rouverte perdrait le texte de l'humain
                    raise RuntimeError(
                        f"locution humaine à rouvrir ({successor.speaker}) : "
                        "une coupure humaine clôt sa frontière"
                    )
                self._writer.add_locution(successor.speaker)
                self._request_generation(successor.speaker)
            case EventType.SILENCE:
                self._open_silence()
            case _:
                self._writer.add_aside_event(successor.type, successor.payload)
                self._open_aside_silence()

    def _hold(self, frontier: Marker, rest: _HumanRest | None) -> None:
        """Une coupure que le présent n'a pas dépassée — anticipée, ou réglée
        à la frontière du présent — retire la parole à un humain : garde ce
        qu'il a transmis au-delà de la frontière, sa fin de parole, et ce
        qu'il transmettra jusqu'à ce que la coupure soit diffusée (spec I.3,
        conception 4.1). S'il est déjà privé de la parole par une coupure
        anticipée, une coupure humaine au présent la lui retire plus tôt :
        ce qui est gardé le reste, et sera jeté quand le présent dépassera
        cette coupure."""
        event = self._transcript.event(frontier.event_index)
        speaker = event.speaker
        if (
            event.type is EventType.LOCUTION
            and speaker in self._reactive
            and speaker not in self._held
        ):
            self._held[speaker] = _Held(frontier, rest, _natural_end(event.end), event.text)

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
            for part, cuts, seq in held.chunks:
                self._speak_tracked(last.speaker, seq, part, cuts)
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
        annotation = self._writer.add_annotation(type, author)
        if self._end_marker() == self._transcript.present:
            # le tick qu'elle ferme est déjà diffusé : la voie réactive la
            # reçoit tout de suite
            operation = annotation_operation(annotation)
            for participant_id in self._reactive:
                if participant_id in annotation.visibility:
                    self._send(participant_id, EngineMessageType.OPERATION, operation)
            self._book.annotation_diffused(author, type)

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
            request_id = self._generation[0]
            self._generation = None
            unsent = [g for g in self._deferred if g.request_id != request_id]
            if len(unsent) == len(self._deferred):
                pending.append(request_id)
            self._deferred = unsent  # pas encore envoyée : rien à annuler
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

    def _duration(self, event_index: int) -> int:
        return self._transcript.event(event_index).duration_ticks

    def _end_marker(self) -> Marker:
        last = len(self._transcript) - 1
        return Marker(last, self._duration(last)) if last >= 0 else Marker(-1, 0)

    def _send(
        self,
        participant_id: str,
        type: EngineMessageType,
        data: ReplicaOperation | Reply | ProtocolError,
    ) -> EngineMessage:
        """Envoie un message à un participant réactif, numéroté pour lui
        (conception 3.4), et le renvoie."""
        self._sent[participant_id] += 1
        message = EngineMessage(type, data, self._sent[participant_id])
        self._outbox.append(SendToReactive(participant_id, message))
        return message

    def _new_id(self) -> int:
        self._last_id += 1
        return self._last_id


#: Les coupures qu'un humain envoie au moteur, au présent (conception 4.2) ;
#: ses fins de parole n'en sont pas : elles ne coupent rien.
_HUMAN_CUTS = frozenset({Action.TAKE_FLOOR, *ASIDE_EVENTS})

def _invalid_text(error: ValueError) -> Refusal:
    return Refusal(RejectReason.INVALID_TEXT, str(error))


#: La priorité des coupures (spec I.6) : piloter un aparté, puis prendre la
#: parole, puis commencer un silence ; une fin naturelle passe après toutes.
_PRIORITY = {**dict.fromkeys(ASIDE_EVENTS, 3), Action.TAKE_FLOOR: 2, Action.START_SILENCE: 1}
_NATURAL_END = 0


def _natural_end(end: EventEnd | None) -> EndCause | None:
    """La cause d'une fin signalée par le locuteur lui-même (spec I.2, II.1) ;
    rien pour une fin posée par une coupure."""
    if end is not None and end.cause in (EndCause.STOP_SPEAKING, EndCause.START_SILENCE):
        return end.cause
    return None

