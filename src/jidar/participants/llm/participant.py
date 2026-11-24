"""Le participant LLM (conception 7.4) : il réalise le protocole de la voie
spéculative avec un vrai modèle, par le service d'inférence partagé.

Il tient sa copie du transcript et ses pensées, construit les questions
(`PromptBuilder`), tire ses actions (spec III.2) et découpe ses segments
(spec III.1). Sans mémoire (phase 4a) : le prompt est le transcript entier.
"""

import logging
import random
import threading
from collections.abc import Callable, Sequence

from jidar.inference import Cancelled, CancelToken, InferenceService
from jidar.protocol import (
    Interruption,
    LlmSegment,
    ReplicaOperation,
    ReplicaOperationKind,
    RequestCancelled,
    apply_to_core,
)
from jidar.transcript import (
    Marker,
    Participant,
    ParticipantRole,
    TextFormat,
    TranscriptCore,
    display_name,
)

from .actions import CATALOG, LlmAction, label, possible_actions, situation
from .prompt import AGIR_LEAD, PromptBuilder, Thought, table_line
from .sheet import ModelSheet

logger = logging.getLogger(__name__)

#: Au-delà de ce multiple de la taille d'un segment sans trouver de mot entier,
#: la locution s'arrête.
_MAX_SEGMENT_GROWTH = 8

#: Ce qui sépare les mots d'un segment ; les espaces insécables n'en sont pas
#: (spec I.4).
_SEPARATORS = " \n"

#: Sous cette masse des numéros possibles, la question a été mal comprise.
_LOW_MASS = 0.5


def corrected(probabilities: dict[LlmAction, float], exponent: float) -> dict[LlmAction, float]:
    """La distribution renormalisée sur les actions envisageables, puis corrigée
    sur le moment d'agir (spec III.2) : p'(rien) = p(rien)^k, les autres
    actions se partageant le reste dans leurs proportions."""
    total = sum(probabilities.values())
    if total <= 0:
        return {LlmAction.NOTHING: 1.0}
    nothing = probabilities.get(LlmAction.NOTHING, 0.0) / total
    acting = 1 - nothing
    new_nothing = nothing**exponent
    out = {LlmAction.NOTHING: new_nothing}
    for action, p in probabilities.items():
        if action is not LlmAction.NOTHING:
            out[action] = (1 - new_nothing) * (p / total) / acting if acting > 0 else 0.0
    return out


def draw(distribution: dict[LlmAction, float], rng: random.Random) -> LlmAction:
    """Une action tirée selon la distribution (ordre des clés)."""
    x = rng.random() * sum(distribution.values())
    for action, p in distribution.items():
        x -= p
        if x < 0:
            return action
    return LlmAction.NOTHING


def common_prefix(lists: Sequence[Sequence[int]]) -> int:
    """La longueur du plus long préfixe commun."""
    if not lists:
        return 0
    shortest = min(len(tokens) for tokens in lists)
    for i in range(shortest):
        token = lists[0][i]
        if any(tokens[i] != token for tokens in lists):
            return i
    return shortest


class LlmParticipant:
    """Participant LLM sans mémoire (phase 4a, conception 7.4)."""

    def __init__(
        self,
        participant_id: str,
        participants: list[Participant],
        service: InferenceService,
        sheet: ModelSheet,
        profile_text: str,
        rng: random.Random | None = None,
        fmt: TextFormat = TextFormat(),
    ):
        self._participant_id = participant_id
        self._replica = TranscriptCore(participants)
        #: Si renseigné, reçoit chaque décision `<agir>` tirée (journal de mise au
        #: point) : un dictionnaire avec le marqueur, les actions proposées, leurs
        #: probabilités brutes et corrigées, l'action tirée et les tokens du prompt.
        self.decision_journal: Callable[[dict], None] | None = None
        self._service = service
        self._sheet = sheet
        self._rng = rng or random.Random()
        game_master = self._replica.participant(participant_id).role is ParticipantRole.GAME_MASTER
        self._builder = PromptBuilder(
            service,
            service.chat_skeleton(sheet.template_options, sheet.end_token, sheet.reply_suffix),
            sheet.system_text(game_master),
            profile_text,
            participant_id,
            display_name(self._replica, participant_id),
            fmt,
            sheet.prefill_units,
            sheet.agir_form,
            table_line(self._replica, participant_id),
            sheet.newline,
        )
        self._digits = [self._single_token(str(n)) for n in range(1, 10)]
        # Une parole commence par une espace : le pré-remplissage finit à la fin
        # d'un mot (ou d'une balise), et un segment ne s'arrête jamais en plein
        # mot (spec III.1) — sans cela, le modèle pourrait prolonger le dernier
        # mot (« chat » -> « chaton »). Une pensée, elle, est un flux de tokens
        # coupé n'importe où : elle peut reprendre en plein mot.
        charset = sheet.constraint or r"[^\n]*"
        self._speech_constraint = f"( {charset})?"
        self._thoughts: list[Thought] = []
        self._lock = threading.Lock()
        self._call: _Call | None = None  # l'appel en cours
        self._cancelled: set[int] = set()  # demandes annulées avant leur début

    def _single_token(self, text: str) -> int:
        tokens = self._service.tokenize(text)
        if len(tokens) != 1:
            raise ValueError(f"{text!r} n'est pas un token unique pour ce modèle : {tokens}")
        return tokens[0]

    # --- protocole --------------------------------------------------------

    @property
    def participant_id(self) -> str:
        return self._participant_id

    @property
    def replica(self) -> TranscriptCore:
        return self._replica

    @property
    def thoughts(self) -> list[Thought]:
        """Les pensées du participant, dans l'ordre (trace)."""
        return list(self._thoughts)

    def thought_text(self, thought: Thought) -> str:
        """Le texte d'une pensée, tel que gardé (trace)."""
        return self._service.detokenize(thought.tokens)

    def speech_prompt(self) -> list[int]:
        """Les tokens du prompt `<parler>` à cet instant (diagnostic)."""
        return self._builder.speech(self._replica, self._thoughts)

    @property
    def action_tokens(self) -> list[int]:
        """Les tokens des numéros d'action « 1 » à « 9 », candidats de
        l'évaluation d'une question `<agir>` (diagnostic, expériences)."""
        return list(self._digits)

    @property
    def speech_constraint(self) -> str:
        """La contrainte d'une génération de parole : une espace de tête, puis
        le jeu de caractères de la fiche (diagnostic, expériences)."""
        return self._speech_constraint

    def apply(self, operation: ReplicaOperation) -> None:
        """Applique l'opération à la copie ; une troncature replie aussi les
        pensées : celles qui commencent après le marqueur sont jetées, celle
        qui le traverse est coupée et redevient en cours — une pensée qui
        commence au marqueur même est gardée, vide : une action d'un autre à
        cette frontière ne l'annule pas (spec I.3, III.4)."""
        apply_to_core(self._replica, operation)
        if operation.kind is not ReplicaOperationKind.TRUNCATE:
            self._builder.invalidate_from(len(self._replica) - 1)
        else:
            (marker,) = operation.data
            self._builder.invalidate_from(marker.event_index)
            kept = []
            for thought in self._thoughts:
                if Marker(thought.event_index, thought.start) > marker:
                    continue
                if thought.event_index == marker.event_index and thought.stop > marker.boundary:
                    del thought.tokens[marker.boundary - thought.start :]
                    thought.closed = False
                kept.append(thought)
            self._thoughts = kept

    def cancel(self, request_id: int) -> None:
        """Annule la demande : en cours, son jeton est déclenché ; pas encore
        commencée, elle est notée et son appel lèvera `RequestCancelled`
        d'emblée. Une demande annulée ne laisse rien : les pensées reviennent
        à leur état du début de l'appel (`_Call`). Appelable depuis n'importe
        quel fil. Une demande sans numéro ne peut pas être annulée (conception
        7.6) : `cancel(None)` lève `TypeError`."""
        if request_id is None:
            raise TypeError("annulation sans numéro de demande")
        with self._lock:
            call = self._call
            if call is not None and call.request_id == request_id:
                call.cancelled = True
            else:
                self._cancelled.add(request_id)
                call = None
        if call is not None:
            call.token.cancel()

    def ask(
        self, event_index: int, start: int, end: int, request_id: int | None = None
    ) -> list[Interruption]:
        with _Call(self, request_id) as token:
            return self._ask(event_index, start, end, token)

    def generate(self, request_id: int | None = None) -> LlmSegment:
        with _Call(self, request_id) as token:
            return self._generate(token)

    # --- demande d'action -------------------------------------------------

    def _thought_at(self, event_index: int, boundary: int) -> Thought | None:
        """La pensée en cours à la frontière, s'il y en a une (commencée avant,
        et pas encore finie à cette frontière)."""
        for thought in reversed(self._thoughts):
            if thought.event_index == event_index and thought.start < boundary:
                if not thought.closed or boundary <= thought.stop:
                    return thought
                return None
        return None

    def _ask(
        self, event_index: int, start: int, end: int, token: CancelToken
    ) -> list[Interruption]:
        """Résout le lot entier (conception 7.4) : les pensées se déroulent à
        l'intérieur, le moteur ne voit que l'action finale."""
        deadline = (event_index, start)
        position = start
        while position < end:
            thought = self._thought_at(event_index, position + 1)
            if thought is not None and not thought.closed and thought.stop < end:
                self._think(thought, end - thought.stop, deadline, token)
            boundaries = list(range(position + 1, end + 1))
            questions = [self.question(event_index, b) for b in boundaries]
            prompts = [tokens for tokens, _ in questions]
            trunk = common_prefix(prompts)
            context = self._service.context(prompts[0][:trunk])
            scores = self._service.score(
                context, [p[trunk:] for p in prompts], self._digits, deadline, token
            )
            self._check_mass(event_index, boundaries, questions, scores)
            restart = None
            for boundary, (prompt, options), score in zip(
                boundaries, questions, scores, strict=True
            ):
                action = self._decide(event_index, boundary, options, score, prompt)
                if action is LlmAction.NOTHING:
                    continue
                if action in CATALOG:
                    return [Interruption(boundary=boundary, kind=CATALOG[action])]
                if action is LlmAction.THINK:
                    self._thoughts.append(Thought(event_index, boundary))
                else:  # arrêter de penser
                    current = self._thought_at(event_index, boundary)
                    del current.tokens[boundary - current.start :]
                    current.closed = True
                    self._drop_if_empty(current)
                restart = boundary
                break
            if restart is None:
                return []
            position = restart
        return []

    def question(self, event_index: int, boundary: int) -> tuple[list[int], list[LlmAction]]:
        """La question `<agir>` posée à une frontière — les tokens du prompt —
        et les actions proposées, dans l'ordre des numéros (aussi pour le
        diagnostic et les expériences)."""
        marker = Marker(event_index, boundary)
        thinking = self._thought_at(event_index, boundary) is not None
        me = self._participant_id
        options = possible_actions(self._replica, me, marker, thinking)
        labels = [
            label(a, self._replica, me, marker, thinking, self._sheet.labels,
                  self._sheet.agir_form)
            for a in options
        ]
        transcript = self._builder.transcript(
            self._replica, marker, self._thoughts, causal=True, follow=AGIR_LEAD
        )
        state = situation(self._replica, me, marker, thinking)
        hands = self._builder.raised_hands(self._replica, marker, causal=True)
        return self._builder.agir(transcript, state, labels, hands), options

    def _check_mass(
        self,
        event_index: int,
        boundaries: Sequence[int],
        questions: Sequence[tuple[list[int], list[LlmAction]]],
        scores: Sequence[dict[int, float]],
    ) -> None:
        """Avertit, une fois par lot, si la masse des numéros possibles tombe
        sous `_LOW_MASS` à l'une des frontières : la question a été mal
        comprise."""
        masses = [
            (sum(score.get(self._digits[n], 0.0) for n in range(len(options))), boundary)
            for boundary, (_, options), score in zip(boundaries, questions, scores, strict=True)
        ]
        mass, boundary = min(masses)
        if mass < _LOW_MASS:
            logger.warning(
                "%s (%d, %d) : masse des numéros possibles %.3f — la question est mal comprise",
                self._participant_id, event_index, boundary, mass,
            )

    def _decide(
        self,
        event_index: int,
        boundary: int,
        options: list[LlmAction],
        score: dict[int, float],
        prompt: Sequence[int] = (),
    ) -> LlmAction:
        raw = {action: score.get(self._digits[n], 0.0) for n, action in enumerate(options)}
        mass = sum(raw.values())
        distribution = corrected(raw, self._sheet.exponent)
        action = draw(distribution, self._rng)
        logger.debug(
            "%s (%d, %d) : %s (masse des numéros possibles %.2f) -> %s",
            self._participant_id, event_index, boundary,
            {a.value: round(p, 3) for a, p in distribution.items()}, mass, action.value,
        )
        if self.decision_journal is not None:
            self.decision_journal({
                "participant": self._participant_id,
                "event_index": event_index,
                "boundary": boundary,
                "raw": {a.value: p for a, p in raw.items()},
                "corrected": {a.value: p for a, p in distribution.items()},
                "action": action.value,
                "prompt": list(prompt),
            })
        return action

    def _think(self, thought: Thought, count: int, deadline, token: CancelToken) -> None:
        """Génère les `count` tokens de pensée suivants (un par tick, spec
        III.4) ; la pensée finit si le modèle émet sa fin de tour ou un saut de
        ligne (ce qui le suit est ignoré)."""
        prompt = self._builder.thinking(self._replica, thought, self._thoughts)
        generation = self._service.generate(
            self._service.context(prompt), [], count, self._sheet.sampling,
            self._sheet.constraint, deadline, token,
        )
        newline = "\n" in generation.text
        thought.tokens += (self._before_newline(generation.tokens) if newline
                           else generation.tokens)
        if generation.end_of_turn or newline or len(generation.tokens) < count:
            thought.closed = True
            self._drop_if_empty(thought)

    def _before_newline(self, tokens: Sequence[int]) -> list[int]:
        """Les tokens avant le premier saut de ligne ; le texte que le token du
        saut de ligne porte avant lui (le point d'un point soudé au saut de
        ligne) est retokenisé."""
        kept: list[int] = []
        for token in tokens:
            text = self._service.detokenize([token])
            if "\n" in text:
                head = text.split("\n", 1)[0]
                return kept + (self._service.tokenize(head) if head else [])
            kept.append(token)
        return kept

    def _drop_if_empty(self, thought: Thought) -> None:
        if thought.closed and not thought.tokens:
            self._thoughts.remove(thought)

    # --- génération -------------------------------------------------------

    def _generate(self, token: CancelToken) -> LlmSegment:
        """Le segment suivant (spec III.1) : N tokens demandés, coupés à la
        dernière fin de mot ; final si le modèle a émis sa fin de tour ou un
        saut de ligne (ce qui le suit est ignoré). Le
        premier segment — sa locution, que le moteur a ouverte, n'a pas encore
        de texte — ne commence pas par une espace, les suivants si."""
        replica = self._replica
        last = len(replica) - 1
        deadline = (last, replica.event(last).duration_ticks) if last >= 0 else (0, 0)
        current = replica.event(last) if last >= 0 else None
        opening = not (
            current is not None
            and current.speaker == self._participant_id
            and current.end is None
            and current.text
        )
        context = self._service.context(self._builder.speech(replica, self._thoughts))
        size = self._sheet.segment_tokens
        limit = _MAX_SEGMENT_GROWTH * self._sheet.segment_tokens
        while True:
            generation = self._service.generate(
                context, [], size, self._sheet.sampling, self._speech_constraint, deadline, token
            )
            text, final = generation.text, generation.end_of_turn
            if "\n" in text:  # un saut de ligne finit la locution ; la suite est ignorée
                text, final = text.split("\n", 1)[0], True
            if final or text.endswith(tuple(_SEPARATORS)):  # fin de tour, ou mot achevé
                text = text.rstrip(_SEPARATORS)
            else:  # le dernier mot est peut-être coupé : il sera régénéré
                cut = max(text.rfind(c) for c in _SEPARATORS)
                text = text[:cut] if cut > 0 else ""
            if not final and not text.strip(_SEPARATORS) and size < limit:
                size *= 2  # pas encore de mot entier : demander plus
                continue
            text = text.lstrip(_SEPARATORS) if opening else text
            if not text.strip(_SEPARATORS):
                if not final:
                    logger.warning("%s : aucun mot entier généré, fin de locution",
                                   self._participant_id)
                return LlmSegment("", True)
            if not opening:  # une seule espace devant la suite
                text = " " + text.lstrip(_SEPARATORS)
            return LlmSegment(text, final)


class _Call:
    """Un appel du moteur, le temps de l'appel : son jeton d'annulation, et
    l'état des pensées à l'entrée. Une demande annulée avant son début lève
    `RequestCancelled` à l'entrée ; les annulations notées pour des demandes
    plus anciennes sont oubliées (les numéros croissent). Une demande annulée
    en cours remet les pensées dans leur état d'entrée — une demande d'action
    a pu en commencer, en prolonger ou en arrêter — et lève `RequestCancelled`
    à la sortie, même si l'appel a pu finir (l'annulation est arrivée après
    son dernier appel au service). Une autre erreur que `Cancelled` remonte
    telle quelle, même annulée : un défaut se signale. Une annulation arrivée
    après la sortie est notée, puis oubliée à la demande suivante."""

    def __init__(self, participant: LlmParticipant, request_id: int | None):
        self._participant = participant
        self.request_id = request_id
        self.token = CancelToken()
        #: annulée par `LlmParticipant.cancel` (sous le verrou du participant)
        self.cancelled = False
        self._thoughts: list[tuple[Thought, list[int], bool]] = []

    def __enter__(self) -> CancelToken:
        participant, request_id = self._participant, self.request_id
        with participant._lock:
            if request_id is not None:
                cancelled = request_id in participant._cancelled
                participant._cancelled = {i for i in participant._cancelled if i > request_id}
                if cancelled:
                    raise RequestCancelled()
            participant._call = self
        self._thoughts = [(t, list(t.tokens), t.closed) for t in participant._thoughts]
        return self.token

    def __exit__(self, kind, error, traceback) -> bool:
        participant = self._participant
        with participant._lock:
            participant._call = None
            cancelled = self.cancelled
        if not cancelled:
            return False  # une erreur, `Cancelled` compris, remonte telle quelle
        for thought, tokens, closed in self._thoughts:
            thought.tokens[:] = tokens
            thought.closed = closed
        participant._thoughts = [thought for thought, _, _ in self._thoughts]
        if kind is not None and not issubclass(kind, Cancelled):
            return False
        raise RequestCancelled() from error
