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

from .actions import CATALOG, LlmAction, label, possible_actions, situation, situation_key
from .prompt import PromptBuilder, Thought, table_line, thought_text
from .sheet import ModelSheet
from .stream import SEPARATORS, Stream, TokenTexts, extend, take

logger = logging.getLogger(__name__)

#: Sous cette masse des numéros possibles, la question a été mal comprise.
_LOW_MASS = 0.5


def corrected(
    probabilities: dict[LlmAction, float], exponents: dict[LlmAction, float]
) -> dict[LlmAction, float]:
    """La distribution d'une décision (spec III.2) : la probabilité que le
    modèle donne au numéro de chaque action envisageable, telle quelle — sans
    renormalisation : la masse tombée sur un token non attendu revient à « ne
    rien faire » —, corrigée pour chaque action autre que « ne rien faire »,
    p'(a) = 1 − (1 − p(a))^k_a — l'exposant k_a, dans ]0, 1], est celui de sa
    situation (réglages de jeu) ; il ramène sa fréquence à l'échelle du tick
    —, et « ne rien faire » prend le reste. Une action sans exposant garde sa
    probabilité. (Sans « ne rien faire » parmi les actions, le reste n'est
    attribué à personne et le tirage se fait entre les autres.)"""
    out = {
        action: 1 - (1 - min(max(p, 0.0), 1.0)) ** exponents.get(action, 1.0)
        for action, p in probabilities.items() if action is not LlmAction.NOTHING
    }
    nothing = max(1 - sum(out.values()), 0.0)
    return {LlmAction.NOTHING: nothing, **out} if LlmAction.NOTHING in probabilities else out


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
        #: Si renseigné, reçoit chaque sortie du modèle, avec son prompt (pour
        #: l'enregistrement d'une partie, conception 8) ; un dictionnaire dont
        #: `kind` dit l'espèce :
        #: - `decision` — une question `<agir>` à la frontière `boundary` de
        #:   l'événement `event_index` : `options` (les actions proposées, dans
        #:   l'ordre des numéros), `digits` (leurs tokens), `scores` (le score
        #:   entier rendu par le service, autres tokens compris), `raw`,
        #:   `corrected`, `action`, `prompt` ;
        #: - `thought` — une reprise du flux d'une pensée commencée à `start` :
        #:   ses ticks ajoutés (`ticks`, leurs textes) commencent après la
        #:   frontière `at` ; `prompt` (le prompt de départ du flux), `raw`
        #:   (ses tokens générés), `taken` (les bornes des tokens repris),
        #:   `finished` ;
        #: - `speech` — un segment de locution demandé quand la dernière
        #:   locution, d'indice `event_index`, durait `boundary` ticks :
        #:   `prompt`, `raw`, `taken` comme pour une pensée, `text` (le segment
        #:   rendu) et `final`.
        #: Les sorties d'une demande annulée en font partie : à l'appelant de
        #: les écarter.
        self.trace: Callable[[dict], None] | None = None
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
        # Une génération nouvelle commence par une espace : le pré-remplissage
        # finit à la fin d'un mot (ou d'une balise) — sans cela, le modèle
        # pourrait prolonger le dernier mot (« chat » -> « chaton ») ; une
        # continuation ne prend que le jeu de caractères (`stream.extend`).
        self._charset = sheet.constraint or r"[^\n]*"
        self._speech_constraint = f"( {self._charset})?"
        self._texts = TokenTexts(service)
        self._texts.prepare(self._charset)
        #: la version de la copie : elle change à chaque opération qui touche le
        #: contexte du participant (`apply`) ; un flux ne vaut que pour la sienne
        self._version = 0
        #: le flux de la locution en cours, et si son dernier segment s'est
        #: inscrit dans la copie depuis qu'il a été rendu
        self._speech: Stream | None = None
        self._inscribed = False
        self._thoughts: list[Thought] = []
        self._lock = threading.Lock()
        self._call: _Call | None = None  # l'appel en cours
        self._cancelled: set[int] = set()  # demandes annulées avant leur début
        #: les pensées d'une partie reprise, en attente du premier appel
        self._restored: list[Thought] | None = None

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
        """Les pensées du participant, dans l'ordre (trace) — celles d'une
        reprise avant le premier appel."""
        return list(self._thoughts if self._restored is None else self._restored)

    def _install_restored(self) -> None:
        """Les pensées d'une reprise prennent place (`restore_thoughts`)."""
        if self._restored is not None:
            self._thoughts, self._restored = self._restored, None

    def thought_text(self, thought: Thought) -> str:
        """Le texte d'une pensée, tel que gardé (trace) : jusqu'au saut de
        ligne qui la finit."""
        return thought_text(self._service.detokenize(thought.tokens))

    def thought_ticks(self, thought: Thought) -> list[str]:
        """Le texte de chaque tick d'une pensée (trace)."""
        return [self._builder.tick_text(tick) for tick in thought.ticks]

    def restore_thoughts(self, thoughts: Sequence[tuple[int, int, Sequence[str], bool]]) -> None:
        """Reprend les pensées d'une partie sauvegardée (conception 4.7), avant
        tout appel : `(événement, frontière de début, texte de chaque tick,
        finie)`. Chaque tick est retokenisé seul — les prompts retokenisent
        de toute façon le texte d'une pensée en entier (règle de
        tokenisation, 7.3) ; une pensée pas finie repart d'un flux nouveau.
        Elles ne prennent place qu'au premier appel : la copie se construit
        d'abord, de l'histoire que le moteur envoie à la reprise, et ses
        annotations replieraient des pensées déjà là (`apply`)."""
        if self._thoughts or self._restored is not None:
            raise RuntimeError("le participant a déjà des pensées")
        tokens: dict[str, tuple[int, ...]] = {}  # un même tick revient souvent

        def tick(text: str) -> tuple[int, ...]:
            if text not in tokens:
                tokens[text] = tuple(self._service.tokenize(text))
            return tokens[text]

        self._restored = [
            Thought(event_index, start, [tick(t) for t in ticks], closed)
            for event_index, start, ticks, closed in sorted(thoughts, key=lambda t: t[:2])
            if ticks
        ]

    def speech_prompt(self) -> list[int]:
        """Les tokens du prompt `<parler>` à cet instant (diagnostic)."""
        self._install_restored()
        return self._builder.speech(self._replica, self._thoughts)

    @property
    def action_tokens(self) -> list[int]:
        """Les tokens des numéros d'action « 1 » à « 9 », candidats de
        l'évaluation d'une question `<agir>` (diagnostic, expériences)."""
        return list(self._digits)

    @property
    def speech_constraint(self) -> str:
        """La contrainte d'une génération de parole nouvelle : une espace de
        tête, puis le jeu de caractères de la fiche (diagnostic, expériences)."""
        return self._speech_constraint

    def apply(self, operation: ReplicaOperation) -> None:
        """Applique l'opération à la copie, et replie les pensées qu'elle
        touche. Une troncature jette celles qui commencent après le marqueur ;
        celle qui le traverse est coupée à la fin du mot où tombe le marqueur
        et redevient en cours — une pensée qui commence au marqueur même est
        gardée, vide : une action d'un autre à cette frontière ne l'annule pas
        (spec I.3, III.4). Une annotation perçue, ajoutée ou retirée, pendant
        une pensée la coupe de même : sa suite sera régénérée, l'annotation
        dans le contexte. La fin du silence arrête la pensée en cours à cette
        fin.

        Les flux de génération (`stream.py`) ne valent que pour la version de
        la copie où ils ont été produits : toute opération change la version,
        sauf celles qui ne changent rien au contexte du participant — le texte
        de sa propre locution qui s'inscrit, le silence qui se prolonge, une
        annotation qu'il ne perçoit pas (liste blanche : une opération inconnue
        invalide les flux)."""
        Kind = ReplicaOperationKind
        removed_seen = (operation.kind is Kind.REMOVE_ANNOTATION
                        and self._removed_is_seen(*operation.data))
        if not self._neutral(operation, removed_seen):
            self._version += 1
        elif operation.kind is Kind.EXTEND_LOCUTION:
            self._inscribed = True
        apply_to_core(self._replica, operation)
        match operation.kind, operation.data:
            case Kind.TRUNCATE, (marker,):
                self._builder.invalidate_from(marker.event_index)
                kept = []
                for thought in self._thoughts:
                    if Marker(thought.event_index, thought.start) > marker:
                        continue
                    if (thought.event_index == marker.event_index
                            and thought.stop > marker.boundary):
                        self._fold(thought, marker.boundary)
                    kept.append(thought)
                self._thoughts = kept
            case Kind.ADD_ANNOTATION, (_, _, visibility, _, _):
                self._builder.invalidate_from(len(self._replica) - 1)
                if self._participant_id in visibility:
                    self._annotation_changed()
            case Kind.REMOVE_ANNOTATION, _:
                self._builder.invalidate_from(len(self._replica) - 1)
                if removed_seen:
                    self._annotation_changed()
            case Kind.END_EVENT, _:
                # une coupure finit le silence : la pensée en cours s'arrête là,
                # ce qui en était déjà généré au-delà n'aura pas lieu (spec III.4)
                last = len(self._replica) - 1
                self._builder.invalidate_from(last)
                end = self._replica.event(last).duration_ticks
                for thought in list(self._thoughts):
                    if thought.event_index == last:
                        del thought.ticks[max(end - thought.start, 0) :]
                        thought.closed = True
                        self._drop_if_empty(thought)
            case _:
                self._builder.invalidate_from(len(self._replica) - 1)

    def _neutral(self, operation: ReplicaOperation, removed_seen: bool) -> bool:
        """L'opération (pas encore appliquée) laisse-t-elle le contexte du
        participant tel quel ? Le texte de sa propre locution ouverte, le
        silence qui se prolonge, une annotation qu'il ne perçoit pas."""
        Kind = ReplicaOperationKind
        match operation.kind, operation.data:
            case Kind.EXTEND_LOCUTION, _:
                last = len(self._replica) - 1
                event = self._replica.event(last) if last >= 0 else None
                return (event is not None and event.speaker == self._participant_id
                        and event.end is None)
            case Kind.EXTEND_SILENCE, _:
                return True
            case Kind.ADD_ANNOTATION, (_, _, visibility, _, _):
                return self._participant_id not in visibility
            case Kind.REMOVE_ANNOTATION, _:
                return not removed_seen
            case _:
                return False

    def _removed_is_seen(self, annotation_type, author) -> bool:
        """L'annotation que le retrait va ôter (à la dernière frontière) est-elle
        perçue ?"""
        last = len(self._replica) - 1
        if last < 0:
            return False
        event = self._replica.event(last)
        for annotation in event.annotations.get(event.duration_ticks - 1, ()):
            if annotation.type is annotation_type and annotation.author == author:
                return self._participant_id in annotation.visibility
        return False

    def _annotation_changed(self) -> None:
        """Une annotation perçue vient d'être ajoutée ou retirée à la dernière
        frontière : les pensées de ce silence qui la dépassent sont coupées à
        la fin du mot où elle tombe (leurs flux, générés sans elle, ne valent
        plus : la version de la copie a changé)."""
        last = len(self._replica) - 1
        frontier = self._replica.event(last).duration_ticks
        for thought in self._thoughts:
            if thought.event_index == last and thought.start < frontier < thought.stop:
                self._fold(thought, frontier)

    def _fold(self, thought: Thought, boundary: int) -> None:
        """Coupe la pensée à la fin du mot où tombe la frontière, et la remet en
        cours : sa suite sera régénérée (spec III.4)."""
        del thought.ticks[self._builder.word_end(thought, boundary - thought.start) :]
        thought.closed = False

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
        self._install_restored()
        with _Call(self, request_id) as token:
            return self._ask(event_index, start, end, token)

    def generate(self, request_id: int | None = None) -> LlmSegment:
        self._install_restored()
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
                self._think(thought, end, deadline, token)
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
                    del current.ticks[boundary - current.start :]
                    current.closed = True
                    current.stream = None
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
        self._install_restored()
        marker = Marker(event_index, boundary)
        thought = self._thought_at(event_index, boundary)
        thinking = thought is not None
        me = self._participant_id
        # au milieu d'un mot de sa pensée, pas d'action discrète (spec III.4)
        inside = thinking and boundary - thought.start < len(thought.ticks) and (
            self._builder.word_end(thought, boundary - thought.start)
            != boundary - thought.start)
        options = possible_actions(self._replica, me, marker, thinking, inside)
        labels = [
            label(a, self._replica, me, marker, thinking, self._sheet.labels)
            for a in options
        ]
        state = situation(self._replica, me, marker, thinking)
        prompt = self._builder.agir(self._replica, marker, self._thoughts, state, labels)
        return prompt, options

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

    def correct(
        self, event_index: int, boundary: int, raw: dict[LlmAction, float]
    ) -> dict[LlmAction, float]:
        """La distribution corrigée d'une décision à la frontière (`corrected`),
        l'exposant de chaque action selon sa situation (aussi pour les
        expériences)."""
        marker = Marker(event_index, boundary)
        me = self._participant_id
        exponents = {
            action: self._sheet.exponents[situation_key(action, self._replica, me, marker, False)]
            for action in raw if action is not LlmAction.NOTHING
        }
        return corrected(raw, exponents)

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
        distribution = self.correct(event_index, boundary, raw)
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
        if self.trace is not None:
            self.trace({
                "kind": "decision",
                "event_index": event_index,
                "boundary": boundary,
                "options": [a.value for a in options],
                "digits": self._digits[: len(options)],
                "scores": dict(score),
                "raw": {a.value: p for a, p in raw.items()},
                "corrected": {a.value: p for a, p in distribution.items()},
                "action": action.value,
                "prompt": tuple(prompt),
            })
        return action

    def _think(self, thought: Thought, end: int, deadline, token: CancelToken) -> None:
        """Prolonge la pensée jusqu'à la frontière `end` (spec III.4) : son flux
        de génération (`stream.py`) est prolongé, et ce qu'on en reprend — des
        mots entiers — s'ajoute à ses ticks, un token par tick, les tokens d'un
        même caractère ensemble. Elle finit avec son flux : fin de tour, saut de
        ligne (qui n'en fait pas partie : le token qui le porte est remplacé par
        ce qui le précède), génération écourtée — ou faute de fin de mot dans la
        réserve."""
        size = self._sheet.thought_tokens or self._sheet.segment_tokens
        limit = self._sheet.reserve_factor * size
        while not thought.closed and thought.stop < end:
            stream = thought.stream
            if stream is None or stream.version != self._version:
                prompt = self._builder.thinking(self._replica, thought, self._thoughts)
                stream = thought.stream = Stream(tuple(prompt), version=self._version)
                stream.horizon = self._next_seen_annotation(thought)
            if not stream.final:
                extend(self._service, self._texts, stream, size, self._sheet.sampling,
                       self._charset, deadline, token)
            taken, at = stream.taken, thought.stop
            tokens, finished = take(self._texts, stream)
            if tokens and "\n" in self._texts.text(tokens[-1]):
                # le saut de ligne finit la pensée sans en faire partie : le token
                # qui le porte est remplacé par ce qui le précède (« .\n » -> « . »)
                before = self._texts.text(tokens[-1]).split("\n", 1)[0]
                tokens = [*tokens[:-1],
                          *(self._service.tokenize(before) if before.strip() else ())]
            ticks = self._texts.ticks(tokens)
            thought.ticks += ticks
            if not finished and stream.pending >= limit:
                logger.warning("%s : pas de fin de mot dans la réserve, fin de pensée",
                               self._participant_id)
                finished = True
            if self.trace is not None:
                self.trace({
                    "kind": "thought",
                    "event_index": thought.event_index,
                    "start": thought.start,
                    "at": at,
                    "ticks": [self._builder.tick_text(tick) for tick in ticks],
                    "prompt": stream.prompt,
                    "raw": list(stream.raw),
                    "taken": (taken, stream.taken),
                    "finished": finished,
                })
            if finished:
                thought.closed = True
                thought.stream = None
            if stream.horizon is not None and thought.stop >= stream.horizon:
                # la pensée atteint une annotation que sa génération n'a pas vue :
                # coupée à la fin du mot, elle repart, l'annotation dans le prompt
                self._fold(thought, stream.horizon)
                thought.stream = None
        self._drop_if_empty(thought)

    def _next_seen_annotation(self, thought: Thought) -> int | None:
        """La frontière de la première annotation perçue au-delà de la pensée,
        dans son silence : son flux, généré sans elle, ne vaut que jusque-là."""
        event = self._replica.event(thought.event_index)
        seen = [position + 1 for position, annotations in event.annotations.items()
                if position + 1 > thought.stop
                and any(self._participant_id in a.visibility for a in annotations)]
        return min(seen, default=None)

    def _drop_if_empty(self, thought: Thought) -> None:
        """Retire une pensée finie sans texte (fin de tour ou saut de ligne
        d'emblée, ou des blancs seuls) : elle n'a rien laissé dans le contexte."""
        if thought.closed and (not thought.ticks or not self.thought_text(thought).strip()):
            self._thoughts.remove(thought)

    # --- génération -------------------------------------------------------

    def _generate(self, token: CancelToken) -> LlmSegment:
        """Le segment suivant (spec III.1). La locution a son flux de
        génération (`stream.py`) : on le prolonge de N tokens à la fois jusqu'à
        une fin de mot, et on rend ce qu'on en reprend ; le reste attend en
        réserve le segment suivant. Le flux ne vaut que si le segment rendu
        s'est inscrit dans la copie, et que rien d'autre ne l'a changée depuis
        (sa version, `apply`) :
        sinon — une annotation perçue, une troncature —, la génération repart
        d'un prompt nouveau, sur la locution telle qu'inscrite. Final si le modèle a fini
        (fin de tour, saut de ligne — ce qui le suit est ignoré), ou faute de
        fin de mot dans la réserve. Le premier segment — sa locution, que le
        moteur a ouverte, n'a pas encore de texte — ne commence pas par une
        espace, les suivants si. Des blancs seuls — insécables compris (spec
        I.4) — ne sont pas un mot : le segment rendu est vide et final."""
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
        version = self._version
        stream = self._speech
        self._speech = None
        if stream is not None and (stream.version != version or not self._inscribed):
            logger.debug("%s : la copie a changé, ou le segment ne s'y est pas inscrit : "
                         "la génération repart du texte inscrit", self._participant_id)
            stream = None
        if stream is None:
            stream = Stream(tuple(self._builder.speech(replica, self._thoughts)))
        size = self._sheet.segment_tokens
        limit = self._sheet.reserve_factor * size
        start = len(stream.raw)
        taken = stream.taken
        text = ""
        while True:
            if not stream.final:
                extend(self._service, self._texts, stream, size, self._sheet.sampling,
                       self._charset, deadline, token)
            tokens, final = take(self._texts, stream)
            # des blancs repris d'abord (après une fin de mot) restent devant
            text += self._service.detokenize(tokens).split("\n", 1)[0] if tokens else ""
            if final or text.strip():
                break
            # sans mot : la réserve, ou les blancs repris, ne grossissent pas sans fin
            if stream.pending >= limit or len(stream.raw) - start >= limit:
                logger.warning("%s : pas de fin de mot dans la réserve, fin de locution",
                               self._participant_id)
                final, text = True, ""
                break
        text = text.rstrip(SEPARATORS)
        text = text.lstrip(SEPARATORS) if opening else text
        if not text.strip():
            segment = LlmSegment("", True)
        else:
            if not opening:  # une seule espace devant la suite
                text = " " + text.lstrip(SEPARATORS)
            segment = LlmSegment(text, final)
            if not final:
                # la version d'entrée : une opération arrivée pendant la génération,
                # sans laquelle elle a été faite, invalide le flux
                stream.version = version
                self._speech = stream
                self._inscribed = False
        if self.trace is not None:
            self.trace({
                "kind": "speech",
                "event_index": deadline[0],
                "boundary": deadline[1],
                "prompt": stream.prompt,
                "raw": list(stream.raw),
                "taken": (taken, stream.taken),
                "text": segment.text,
                "final": segment.final,
            })
        return segment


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
        self._thoughts: list[tuple[Thought, list, bool, Stream | None]] = []
        self._speech: Stream | None = None
        self._inscribed = False

    def __enter__(self) -> CancelToken:
        participant, request_id = self._participant, self.request_id
        with participant._lock:
            if request_id is not None:
                cancelled = request_id in participant._cancelled
                participant._cancelled = {i for i in participant._cancelled if i > request_id}
                if cancelled:
                    raise RequestCancelled()
            participant._call = self
        self._thoughts = [(t, list(t.ticks), t.closed, t.stream and t.stream.copy())
                          for t in participant._thoughts]
        self._speech = participant._speech and participant._speech.copy()
        self._inscribed = participant._inscribed
        return self.token

    def __exit__(self, kind, error, traceback) -> bool:
        participant = self._participant
        with participant._lock:
            participant._call = None
            cancelled = self.cancelled
        if not cancelled:
            return False  # une erreur, `Cancelled` compris, remonte telle quelle
        for thought, ticks, closed, stream in self._thoughts:
            thought.ticks[:] = ticks
            thought.closed = closed
            thought.stream = stream
        participant._thoughts = [thought for thought, *_ in self._thoughts]
        participant._speech = self._speech
        participant._inscribed = self._inscribed
        if kind is not None and not issubclass(kind, Cancelled):
            return False
        raise RequestCancelled() from error
