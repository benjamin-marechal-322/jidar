"""L'enregistrement d'une partie (conception 8) : tout ce qu'il faut pour la
revoir frontière par frontière dans la visionneuse (`demos/visionneuse.html`)
— la vue d'ensemble en morceaux datés, les frontières et leurs instants, et,
pour chaque participant LLM, ses prompts et les sorties brutes du modèle :
les décisions `<agir>`, les reprises de ses pensées, les segments de ses
locutions.

Les participants LLM sont enveloppés (`RecordedParticipant`) : leur trace
(`LlmParticipant.trace`) est recueillie appel par appel, et celle d'un
appel annulé est écartée. Ne reste à l'écriture que l'histoire finale : ce
qui suit une troncature de la copie du participant (l'anticipation jetée)
est oublié, comme ce qui suit le présent ; d'une même frontière, seule la
dernière sortie est gardée.

Le gros d'un enregistrement, ce sont les prompts : des dizaines de milliers
de tokens, à chaque tick, pour chaque participant. Ils sont écrits en texte,
chacun comme une différence avec le précédent de sa série (même
participant, même espèce), le texte entier de loin en loin. Leur texte est
calculé au fil de la partie, sans tout détokeniser : on ne détokenise que
la fin qui diffère du prompt précédent, depuis un ancrage commun (`_Series`)
; le calcul est vérifié de loin en loin contre une détokenisation entière.
"""

import gzip
import json
import logging
import queue
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jidar.engine import Engine
from jidar.engine.actions import next_word_boundary
from jidar.inference import InferenceService
from jidar.participants.llm import LlmParticipant
from jidar.protocol import (
    Interruption,
    LlmSegment,
    ReplicaOperation,
    ReplicaOperationKind,
    RequestCancelled,
)
from jidar.protocol.history import (
    decode_operations,
    decode_participants,
    encode_operations,
    encode_participants,
    history_operations,
    rebuild,
)
from jidar.transcript import (
    EndCause,
    EventType,
    Marker,
    Span,
    ThoughtNote,
    Transcript,
    TranscriptCore,
    overview_lines,
    render_overview,
)
from jidar.transcript.overview import OVERVIEW_INDENT
from jidar.transcript.presentation import display_name

logger = logging.getLogger(__name__)

#: Le format des fichiers, et sa version.
FORMAT = "jidar-partie"
VERSION = 1

#: Combien de tokens communs avant la fin qui diffère sont détokenisés avec
#: elle : un ancrage, pour que le texte de la fin ne dépende pas de son début.
ANCHOR_TOKENS = 4
#: Tous les combien de prompts d'une série le calcul du texte est vérifié
#: contre une détokenisation entière (et les premiers de chaque série).
VERIFY_EVERY = 50
VERIFY_FIRST = 3
#: Tous les combien de prompts d'une série le texte entier est écrit (plutôt
#: qu'une différence avec le précédent) : la visionneuse n'a jamais plus de
#: tant de différences à appliquer.
KEYFRAME_EVERY = 200
#: Le texte qui précède ce qu'on détokenise : les tokenizers qui retirent
#: l'espace de tête du premier token la retirent de lui.
SENTINEL = "x"


def common_prefix(a: Sequence, b: Sequence, chunk: int = 256) -> int:
    """La longueur du plus long début commun de deux séquences (tokens ou
    textes), comparées par blocs."""
    n = min(len(a), len(b))
    i = 0
    while i + chunk <= n and a[i : i + chunk] == b[i : i + chunk]:
        i += chunk
    while i < n and a[i] == b[i]:
        i += 1
    return i


def common_suffix(a: str, b: str, limit: int, chunk: int = 256) -> int:
    """La longueur de la plus longue fin commune de deux textes, au plus
    `limit` (pour ne pas empiéter sur leur début commun)."""
    n = min(len(a), len(b), limit)
    la, lb = len(a), len(b)
    i = 0
    while i + chunk <= n and a[la - i - chunk : la - i] == b[lb - i - chunk : lb - i]:
        i += chunk
    while i < n and a[la - i - 1] == b[lb - i - 1]:
        i += 1
    return i


def thought_notes(
    participants: Mapping[str, LlmParticipant], present: Marker | None = None,
) -> dict[int, list[ThoughtNote]]:
    """Les pensées des LLM, pour la vue d'ensemble (conception 2.9), par index
    du silence où elles ont lieu, tick par tick — jusqu'au présent du moteur
    s'il est donné : une copie pense jusqu'à la fin du lot demandé, plus loin
    que lui, et ce qu'elle pense au-delà n'a pas (encore) eu lieu."""
    notes: dict[int, list[ThoughtNote]] = {}
    for pid, participant in participants.items():
        for thought in participant.thoughts:
            note = _note_until(pid, thought.event_index, thought.start,
                               participant.thought_ticks(thought), thought.closed, present)
            if note is not None:
                notes.setdefault(thought.event_index, []).append(note)
    return notes


def _note_until(
    author: str, event_index: int, start: int, ticks: Sequence[str], closed: bool,
    present: Marker | None,
) -> ThoughtNote | None:
    """Une pensée telle que la vue d'ensemble la montre au présent (s'il est
    donné) : rien d'un silence à venir, et dans le silence du présent, ses
    ticks jusqu'à lui, la pensée alors inachevée ; None s'il n'en reste rien."""
    ticks = tuple(ticks)
    if present is not None:
        if event_index > present.event_index:
            return None
        if event_index == present.event_index:
            kept = max(present.boundary - start, 0)
            if kept < len(ticks):
                ticks, closed = ticks[:kept], False
    return ThoughtNote(author, start, ticks, closed) if ticks else None


def recorded_overview(path: str | Path) -> str:
    """La vue d'ensemble d'une partie enregistrée, telle que le juge l'a lue
    à la fin de la partie (`TableGame.overview`) : le transcript jusqu'au
    présent — la dernière frontière de l'enregistrement —, les pensées des
    LLM jusqu'à lui. De quoi faire rejuger une partie sans la rejouer
    (conception 9.6)."""
    data = read(path)
    if "transcript" not in data:
        raise ValueError(f"enregistrement sans transcript : {path}")
    core = rebuild(decode_participants(data["transcript"]["participants"]),
                   decode_operations(data["transcript"]["operations"]))
    if not data["frontiers"]:
        return render_overview(core)
    event_index, boundary, _ = data["frontiers"][-1]
    present = Marker(event_index, boundary)
    core.delete_after(present)  # la fin du mot qui suit le présent : pas encore dite
    notes: dict[int, list[ThoughtNote]] = {}
    for pid, items in data["thoughts"].items():
        for event, start, ticks, closed in items:
            note = _note_until(pid, event, start, ticks, closed, present)
            if note is not None:
                notes.setdefault(event, []).append(note)
    return render_overview(core, thoughts=notes)


class _Texts:
    """Les textes de tokens, détokenisés derrière une sentinelle : le texte
    d'une suite de tokens ne dépend pas de ce qu'elle soit en tête (l'espace
    de tête d'un tokenizer SentencePiece). Les textes d'un token seul sont
    gardés en cache."""

    def __init__(self, service: InferenceService):
        self._service = service
        self._sentinel = tuple(service.tokenize(SENTINEL))
        self._head = service.detokenize(self._sentinel)
        self._pieces: dict[int, str] = {}

    def text(self, tokens: Sequence[int]) -> str:
        if not tokens:
            return ""
        text = self._service.detokenize([*self._sentinel, *tokens])
        if not text.startswith(self._head):  # la sentinelle s'est soudée : sans elle
            return self._service.detokenize(tokens)
        return text[len(self._head) :]

    def piece(self, token: int) -> str:
        if token not in self._pieces:
            self._pieces[token] = self.text([token])
        return self._pieces[token]

    def pieces(self, tokens: Sequence[int]) -> None:
        for token in tokens:
            self.piece(token)

    @property
    def vocabulary(self) -> dict[int, str]:
        return dict(self._pieces)


class _Series:
    """Les prompts successifs d'une série (un participant, une espèce de
    sortie) : le texte de chacun, calculé depuis le précédent. On garde le
    dernier prompt et son texte ; chaque prompt nouveau rend son texte comme
    `(c, tail)` : les `c` premiers caractères du texte précédent, puis
    `tail`.

    Le texte vient de la fin qui diffère, détokenisée avec un ancrage de
    quelques tokens communs, et de ce qui précède l'ancrage dans le texte
    précédent — trouvé en détokenisant de même la fin du prompt précédent.
    L'ancrage commence à un token qui commence un caractère : un token
    seul dont le texte porte un caractère de remplacement (« � ») est un
    morceau d'octets, on recule devant lui. Après un écart à la
    vérification, la série n'est plus calculée ainsi : chaque prompt est
    détokenisé en entier."""

    def __init__(self, service: InferenceService, texts: _Texts):
        self._service = service
        self._texts = texts
        self._tokens: tuple[int, ...] | None = None
        self._text = ""
        self._count = 0
        self._distrusted = False

    def advance(self, tokens: Sequence[int]) -> tuple[int, str]:
        tokens = tuple(tokens)
        previous, before = self._tokens, self._text
        text = None
        if previous is not None and not self._distrusted:
            anchor = max(common_prefix(previous, tokens) - ANCHOR_TOKENS, 0)
            while anchor > 0 and "�" in self._texts.piece(tokens[anchor]):
                anchor -= 1
            if anchor > 0:
                old_tail = self._texts.text(previous[anchor:])
                if before.endswith(old_tail):
                    text = before[: len(before) - len(old_tail)] + self._texts.text(tokens[anchor:])
        self._count += 1
        if text is None or self._count <= VERIFY_FIRST or self._count % VERIFY_EVERY == 0:
            full = self._service.detokenize(tokens)
            if text is not None and text != full:
                logger.warning("enregistrement : texte de prompt mal reconstitué (prompt n° %d "
                               "de sa série) : la série sera détokenisée en entier",
                               self._count)
                self._distrusted = True
            text = full
        self._tokens, self._text = tokens, text
        start = common_prefix(before, text)
        return start, text[start:]


@dataclass
class _Entry:
    """Une sortie enregistrée : son espèce, sa frontière, ce qui en est
    écrit (`data`), et le texte de son prompt par rapport au précédent de sa
    série (`_Series.advance`). `dropped` : jetée avec l'anticipation."""

    kind: str
    event_index: int
    boundary: int
    data: dict[str, Any]
    prompt: tuple[int, str]
    dropped: bool = False

    def after(self, marker: Marker) -> bool:
        """La sortie est-elle au-delà du marqueur — de ce qui reste après une
        troncature à ce marqueur, ou de ce qui est diffusé au présent ? Une
        décision à la frontière même la précède (elle n'en voit que ce qui
        précède) ; une pensée ou un segment qui part de cette frontière la
        suit."""
        if self.event_index != marker.event_index:
            return self.event_index > marker.event_index
        if self.kind == "decision":
            return self.boundary > marker.boundary
        return self.boundary >= marker.boundary


@dataclass
class _Trace:
    """Les sorties d'un participant LLM, par espèce, dans l'ordre."""

    entries: list[_Entry] = field(default_factory=list)


class RecordedParticipant:
    """Un participant LLM dont les sorties sont enregistrées : il se donne au
    pilote à la place du participant (même protocole, `SpeculativeParticipant`).
    La trace d'un appel n'est remise qu'à sa fin, et pas s'il est annulé ;
    une troncature de la copie est remise à son tour."""

    def __init__(self, participant: LlmParticipant, recorder: "GameRecorder"):
        self.participant = participant
        self.participant_id = participant.participant_id
        self._recorder = recorder
        self._records: list[dict] = []
        participant.trace = self._records.append

    def apply(self, operation: ReplicaOperation) -> None:
        self.participant.apply(operation)
        if operation.kind is ReplicaOperationKind.TRUNCATE:
            self._recorder._submit(("truncate", self.participant_id, operation.data[0]))

    def ask(
        self, event_index: int, start: int, end: int, request_id: int | None = None
    ) -> list[Interruption]:
        return self._call(self.participant.ask, event_index, start, end, request_id=request_id)

    def generate(self, request_id: int | None = None) -> LlmSegment:
        return self._call(self.participant.generate, request_id=request_id)

    def cancel(self, request_id: int) -> None:
        self.participant.cancel(request_id)

    def _call(self, method, *args, **kwargs):
        self._records = []
        self.participant.trace = self._records.append
        try:
            return method(*args, **kwargs)
        except RequestCancelled:
            self._records = []
            raise
        finally:
            if self._records:
                self._recorder._submit(("records", self.participant_id, self._records))
            self._records = []


class GameRecorder:
    """L'enregistrement d'une partie : `wrap` enveloppe les participants LLM
    à donner au pilote, `write` écrit l'enregistrement (à tout moment entre
    deux tours du pilote, et à la fin), `close` arrête son fil.

    Les sorties sont traitées dans un fil à part — le texte des prompts y
    est calculé, sans retarder les participants —, dans l'ordre où elles
    arrivent ; `write` attend qu'il ait tout traité. Une sortie dont le
    traitement échoue (le serveur ne répond pas) est journalisée et
    perdue : l'enregistrement, outil de diagnostic, n'arrête pas la partie. `meta` : ce que
    l'enregistrement dit de la partie (modèle, fiche, graine…)."""

    def __init__(
        self,
        engine: Engine,
        service: InferenceService,
        participants: Mapping[str, LlmParticipant],
        meta: Mapping[str, Any] | None = None,
        resume: "Resume | None" = None,
    ):
        """`resume` : la reprise d'où part la partie (`load_resume`) ; ses
        sorties d'avant la frontière de reprise sont recopiées, pour que
        l'enregistrement couvre toute la partie — sauf si le modèle a
        changé (les tokens ne seraient plus les mêmes)."""
        self._engine = engine
        self._prelude: dict[str, dict[str, list[dict]]] = {}
        self._prelude_vocabulary: dict[str, str] = {}
        model = (meta or {}).get("modele")
        if resume is not None and model is not None and resume.data["meta"].get("modele") == model:
            self._prelude = {
                pid: {kind: [o for o in series if o["frontier"] < resume.frontier]
                      for kind, series in outputs.items()}
                for pid, outputs in resume.data["llm"].items() if pid in participants
            }
            self._prelude_vocabulary = dict(resume.data["vocabulary"])
        elif resume is not None:
            logger.warning("reprise d'une partie d'un autre modèle : ses sorties ne sont pas "
                           "recopiées")
        self._service = service
        self._participants = dict(participants)
        self.meta = dict(meta or {})
        self._texts = _Texts(service)
        self._series: dict[tuple[str, str], _Series] = {}
        self._traces = {pid: _Trace() for pid in self._participants}
        self._queue: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._work, name="enregistrement", daemon=True)
        self._thread.start()

    def wrap(self) -> dict[str, RecordedParticipant]:
        """Les participants à donner au pilote."""
        return {pid: RecordedParticipant(p, self) for pid, p in self._participants.items()}

    # --- le fil de traitement ------------------------------------------

    def _submit(self, item: tuple) -> None:
        self._queue.put(item)

    def _work(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                self._process(item)
            finally:
                self._queue.task_done()

    def _process(self, item: tuple) -> None:
        match item:
            case ("truncate", pid, marker):
                for entry in self._traces[pid].entries:
                    if not entry.dropped and entry.after(marker):
                        entry.dropped = True
            case ("records", pid, records):
                for record in records:
                    try:
                        self._traces[pid].entries.append(self._entry(pid, record))
                    except Exception:
                        logger.exception("enregistrement : sortie de %s perdue (%s en %d, %d)",
                                         pid, record.get("kind"), record.get("event_index", -1),
                                         record.get("boundary", record.get("at", -1)))

    def _prompt(self, pid: str, kind: str, tokens: Sequence[int]) -> tuple[int, str]:
        key = (pid, kind)
        if key not in self._series:
            self._series[key] = _Series(self._service, self._texts)
        return self._series[key].advance(tokens)

    def _entry(self, pid: str, record: dict) -> _Entry:
        texts = self._texts
        match record["kind"]:
            case "decision":
                options = record["options"]
                digits = record["digits"]
                scores = record["scores"]
                others = sorted(((t, p) for t, p in scores.items()
                                 if t not in digits and p > 0), key=lambda x: -x[1])
                texts.pieces(digits)
                texts.pieces([t for t, _ in others])
                data = {
                    "options": options,
                    "digits": digits,
                    "expected": [record["raw"].get(a, 0.0) for a in options],
                    "others": [[t, p] for t, p in others],
                    "corrected": [record["corrected"].get(a, 0.0) for a in options],
                    "action": options.index(record["action"]),
                }
                prompt = self._prompt(pid, "decision", record["prompt"])
                return _Entry("decision", record["event_index"], record["boundary"], data, prompt)
            case "thought" | "speech" as kind:
                raw = record["raw"]
                start, stop = record["taken"]
                texts.pieces(raw[start:])
                data = {
                    "raw": raw[start:],
                    "taken": stop - start,
                    "raw_text": texts.text(raw[start:stop]),
                    "reserve_text": texts.text(raw[stop:]),
                }
                if kind == "thought":
                    data |= {"start": record["start"], "ticks": record["ticks"],
                             "finished": record["finished"]}
                    boundary = record["at"]
                else:
                    data |= {"text": record["text"], "final": record["final"]}
                    boundary = record["boundary"]
                prompt = self._prompt(pid, kind, (*record["prompt"], *raw[:start]))
                return _Entry(kind, record["event_index"], boundary, data, prompt)
        raise ValueError(f"sortie inconnue : {record['kind']!r}")

    def _drain(self) -> None:
        self._queue.join()

    def close(self) -> None:
        """Arrête le fil, après tout ce qui lui a été remis."""
        self._queue.put(None)
        self._thread.join()

    # --- l'écriture -----------------------------------------------------

    def build(self) -> dict[str, Any]:
        """L'enregistrement, tel qu'écrit (en JSON)."""
        self._drain()
        engine = self._engine
        present = engine.transcript.present
        transcript = engine.transcript.core_until(present)
        frontiers, index = self._frontiers(transcript)
        participants = transcript.participants
        return {
            "format": FORMAT,
            "version": VERSION,
            "meta": self.meta,
            "participants": [
                {"id": pid, "name": display_name(transcript, pid), "role": p.role.value,
                 "llm": pid in self._participants}
                for pid, p in participants.items()
            ],
            "frontiers": frontiers,
            "actions": self._actions(transcript, index),
            "overview": self._overview(transcript, present, index),
            "llm": {pid: self._outputs(pid, present, index, transcript)
                    for pid in self._participants},
            "vocabulary": self._prelude_vocabulary | {
                str(t): text for t, text in sorted(self._texts.vocabulary.items())},
            # de quoi reprendre la partie (conception 4.7) : le transcript
            # jusqu'à la fin du mot où tombe le présent
            "transcript": {
                "participants": encode_participants(participants.values()),
                "operations": encode_operations(history_operations(
                    engine.transcript.core_until(_word_end(engine.transcript, present)))),
            },
            "thoughts": {pid: [[t.event_index, t.start, p.thought_ticks(t), t.closed]
                               for t in p.thoughts]
                         for pid, p in self._participants.items()},
        }

    def write(self, path: str | Path) -> None:
        """Écrit l'enregistrement (JSON compressé par gzip) : à côté, puis
        renommé — le fichier est toujours entier."""
        target = Path(path)
        staging = target.with_name(target.name + ".tmp")
        data = json.dumps(self.build(), ensure_ascii=False, separators=(",", ":"))
        with gzip.open(staging, "wt", encoding="utf-8", compresslevel=6) as out:
            out.write(data)
        staging.replace(target)

    def _frontiers(self, transcript) -> tuple[list[list], dict[tuple[int, int], int]]:
        """Les frontières de la partie jusqu'au présent, dans l'ordre —
        `[événement, frontière, instant en secondes]`, frontières ≥ 1 : la
        frontière 0 d'un événement est l'instant de la fin du précédent —, et
        l'index de chacune."""
        frontiers, index = [], {}
        now = 0.0
        for e, event in enumerate(transcript.events):
            for b in range(1, event.duration_ticks + 1):
                now += self._engine.tick_duration(e, b - 1)
                index[(e, b)] = len(frontiers)
                frontiers.append([e, b, round(now, 3)])
        return frontiers, index

    @staticmethod
    def _actions(transcript, index) -> list[int]:
        """Les frontières où quelqu'un a agi d'une façon que le transcript
        garde : la fin d'un événement (une prise de parole, une coupure, la
        fin d'une locution), une annotation (une main levée, une demande
        d'aparté…)."""
        actions = set()
        events = transcript.events
        for e, event in enumerate(events):
            # la fin d'un événement d'aparté n'est pas une action : il finit
            # aussitôt, avec le silence créé avec lui
            if e > 0 and events[e - 1].type in (EventType.LOCUTION, EventType.SILENCE):
                actions.add(index[(e - 1, events[e - 1].duration_ticks)])
            for position in event.annotations:
                if (e, position + 1) in index:
                    actions.add(index[(e, position + 1)])
        return sorted(actions)

    def _thoughts(self, present: Marker) -> dict[int, list[ThoughtNote]]:
        """Les pensées des LLM, jusqu'au présent, pour la vue d'ensemble."""
        return thought_notes(self._participants, present)

    def _overview(self, transcript, present: Marker, index) -> list[list[list]]:
        """La vue d'ensemble, en lignes de morceaux `[texte, à partir de
        quelle frontière il est passé, auteur]` ; l'en-tête d'un silence
        (`[Silence 1,6 s]`) porte en plus l'index de son événement : la
        visionneuse y montre le temps écoulé quand la frontière est dans ce
        silence."""
        events = transcript.events

        def past_from(event: int, boundary: int, strict: bool) -> int:
            if boundary == 0:  # le même instant que la fin du précédent
                if event == 0:
                    return 0
                event, boundary = event - 1, events[event - 1].duration_ticks
            position = index.get((event, boundary), len(index))
            return position + 1 if strict else position

        def piece(span: Span) -> list:
            out = [span.text, past_from(span.event, span.boundary, span.strict), span.author]
            header = (events[span.event].type is EventType.SILENCE and span.boundary == 1
                      and not span.strict and not span.text.startswith(OVERVIEW_INDENT))
            return [*out, span.event] if header else out

        return [[piece(span) for span in line]
                for line in overview_lines(transcript, thoughts=self._thoughts(present))]

    def _happened(self, pid: str, entry: _Entry, transcript, stops) -> bool:
        """La sortie est-elle entrée dans la partie, au moins en partie ? Un
        segment, si sa locution s'est prolongée au-delà de sa frontière — ou,
        vide, s'il l'a finie ; une reprise de pensée, si sa pensée va
        au-delà de sa frontière. Ce que les troncatures n'écartent pas :
        une génération annulée par une coupure à la fin du transcript, sans
        troncature (conception 7.4), une pensée arrêtée."""
        match entry.kind:
            case "speech":
                if entry.event_index >= len(transcript):
                    return False
                event = transcript.event(entry.event_index)
                if event.type is not EventType.LOCUTION or event.speaker != pid:
                    return False
                if entry.boundary < event.duration_ticks:
                    return True
                return (entry.data["final"] and not entry.data["text"].strip()
                        and event.end is not None and event.end.author == pid
                        and event.end.cause is EndCause.STOP_SPEAKING)
            case "thought":
                stop = stops.get((entry.event_index, entry.data["start"]))
                return stop is not None and entry.boundary < stop
        return True

    def _outputs(self, pid: str, present: Marker, index, transcript) -> dict[str, list[dict]]:
        """Les sorties gardées d'un participant, par espèce : ni jetées, ni
        au-delà du présent, entrées dans la partie (`_happened`), la dernière
        de chaque frontière ; le texte de chaque prompt, en entier ou par
        rapport au précédent écrit."""
        entries = self._traces[pid].entries
        stops = {(t.event_index, t.start): t.stop for t in self._participants[pid].thoughts}
        kept: dict[tuple[str, int, int], int] = {}
        for n, entry in enumerate(entries):
            if (not entry.dropped and not entry.after(present)
                    and (entry.event_index, entry.boundary) in index
                    and self._happened(pid, entry, transcript, stops)):
                kept[(entry.kind, entry.event_index, entry.boundary)] = n
        chosen = set(kept.values())
        prelude = self._prelude.get(pid, {})
        outputs: dict[str, list[dict]] = {kind: list(prelude.get(kind, []))
                                          for kind in ("decision", "thought", "speech")}
        texts: dict[str, str] = {}
        written: dict[str, str | None] = {kind: None for kind in outputs}
        for n, entry in enumerate(entries):
            c, tail = entry.prompt
            text = texts.get(entry.kind, "")[:c] + tail
            texts[entry.kind] = text
            if n not in chosen:
                continue
            series = outputs[entry.kind]
            previous = written[entry.kind]
            if previous is None or len(series) % KEYFRAME_EVERY == 0:
                prompt: dict[str, Any] = {"text": text}
            else:
                start = common_prefix(previous, text)
                end = common_suffix(previous, text, min(len(previous), len(text)) - start)
                prompt = {"diff": [start, end, text[start : len(text) - end]]}
            written[entry.kind] = text
            series.append({
                "frontier": index[(entry.event_index, entry.boundary)],
                "prompt": prompt,
                **entry.data,
            })
        return outputs


# --- la reprise ---------------------------------------------------------------


@dataclass
class Resume:
    """De quoi reprendre une partie enregistrée (conception 4.7) : son passé,
    ramené à l'instant d'une décision à la frontière de reprise (son index,
    `frontier`, et son marqueur, le présent de la reprise) — avec, après
    lui, la fin du mot en cours —, et les pensées des LLM jusque-là
    (`LlmParticipant.restore_thoughts`) ; `data`, l'enregistrement."""

    past: TranscriptCore
    thoughts: dict[str, list[tuple[int, int, list[str], bool]]]
    frontier: int
    marker: Marker
    data: dict[str, Any]


def read(path: str | Path) -> dict[str, Any]:
    """Un enregistrement écrit par `GameRecorder.write`."""
    with gzip.open(path, "rt", encoding="utf-8") as source:
        data = json.load(source)
    if data.get("format") != FORMAT:
        raise ValueError(f"pas un enregistrement de partie : {path}")
    return data


def load_resume(path: str | Path, frontier: int | None = None) -> Resume:
    """La reprise d'une partie enregistrée à l'index de frontière
    `frontier` (la dernière par défaut : la partie continue là où elle
    s'était arrêtée). Le passé n'a que ce qu'une décision à cette frontière
    voit (`TranscriptCore.rewind_to`) : ce qui s'y joue est à rejouer. Une
    frontière au bout d'un événement d'aparté cède la place à la suivante,
    l'ouverture du silence créé avec lui : un passé finit par une locution
    ou un silence en cours."""
    data = read(path)
    if "transcript" not in data:
        raise ValueError(f"enregistrement sans transcript, d'avant la reprise : {path}")
    participants = decode_participants(data["transcript"]["participants"])
    operations = decode_operations(data["transcript"]["operations"])
    frontiers = data["frontiers"]
    index = len(frontiers) - 1 if frontier is None else frontier
    if not 0 <= index < len(frontiers):
        raise ValueError(f"frontière {index + 1} hors de la partie (de 1 à {len(frontiers)}, "
                         "numérotées comme dans la visionneuse)")
    normalizer = Transcript(participants)  # le contenu canonique d'un segment
    while True:
        event_index, boundary, _ = frontiers[index]
        marker = Marker(event_index, boundary)
        past = rebuild(participants, operations)
        tail = _word_tail(past, marker, data, normalizer)
        past.rewind_to(marker)
        if past.event(len(past) - 1).type in (EventType.LOCUTION, EventType.SILENCE):
            if tail is not None:
                past.extend_locution(*tail)
            break
        if index + 1 >= len(frontiers):
            raise ValueError("la partie finit par un événement d'aparté : rien à reprendre")
        index += 1
    thoughts = {pid: _thoughts_until(notes, marker) for pid, notes in data["thoughts"].items()}
    return Resume(past, thoughts, index, marker, data)


def _word_end(transcript: Transcript, marker: Marker) -> Marker:
    """La fin du mot où tombe le marqueur, dans une locution ; le marqueur
    lui-même ailleurs, ou entre deux mots."""
    if marker.event_index < 0:
        return marker
    event = transcript.event(marker.event_index)
    if event.type is not EventType.LOCUTION or marker.boundary < 1:
        return marker
    return Marker(marker.event_index, next_word_boundary(event, marker.boundary))


def _word_tail(core: TranscriptCore, marker: Marker, data: dict, normalizer: Transcript
               ) -> tuple[str, tuple[int, ...]] | None:
    """La fin du mot où tombe le marqueur dans une locution — ce qui est déjà
    dit au-delà de lui, que la reprise garde (conception 4.7) —, en contenu
    canonique `(texte, bornes des ticks)` ; rien entre deux mots. Elle est
    dans le transcript enregistré si la locution se prolongeait ; si elle a
    été coupée au marqueur, dans le dernier segment généré avant lui par
    son locuteur, un LLM (son texte, recanonisé à la suite de ce qui le
    précédait) ; sinon, elle est perdue (le texte d'un humain coupé)."""
    if marker.event_index >= len(core) or marker.boundary < 1:
        return None
    event = core.event(marker.event_index)
    if event.type is not EventType.LOCUTION:
        return None
    text, cuts = event.text, event.cuts
    cut = event.end is not None and event.end.cause is not EndCause.STOP_SPEAKING
    if cut:  # coupée, peut-être au milieu d'un mot : la suite est dans le segment
        found = _segment_text(event, Marker(marker.event_index, event.duration_ticks), data,
                              normalizer)
        if found is not None:
            text, cuts = found
    b = marker.boundary
    if b >= len(cuts) or _between_words(text, cuts, b):
        if cut and b == len(cuts) and text == event.text and text and text[-1] != " ":
            logger.warning("reprise : la fin du mot de %s, coupée, n'est pas connue",
                           event.speaker)
        return None
    end = b
    while end < len(cuts) and not _between_words(text, cuts, end):
        end += 1
    if end == len(cuts) and cut and text == event.text:
        logger.warning("reprise : la fin du mot de %s, coupée, n'est pas connue", event.speaker)
    base = cuts[b - 1]
    return text[base : cuts[end - 1]], tuple(c - base for c in cuts[b:end])


def _between_words(text: str, cuts: Sequence[int], boundary: int) -> bool:
    """La frontière d'une locution est-elle entre deux mots
    (`is_word_boundary`), son texte et ses bornes donnés ?"""
    position = cuts[boundary - 1]
    return position in (0, len(text)) or text[position] == " "


def _segment_text(event, marker: Marker, data: dict, normalizer: Transcript
                  ) -> tuple[str, tuple[int, ...]] | None:
    """Le texte et les bornes d'une locution coupée au marqueur, prolongée du
    dernier segment que son locuteur avait généré avant lui ; rien s'il n'y
    en a pas, ou s'il ne s'accorde pas avec ce qui est inscrit."""
    if event.end is None:
        return None
    frontiers = data["frontiers"]
    segments = [o for o in data["llm"].get(event.speaker, {}).get("speech", [])
                if frontiers[o["frontier"]][0] == marker.event_index
                and frontiers[o["frontier"]][1] < marker.boundary and o["text"].strip()]
    if not segments:
        return None
    start = frontiers[segments[-1]["frontier"]][1]
    prefix = event.text[: event.cuts[start - 1]]
    try:
        part, part_cuts = normalizer.canonical_part(segments[-1]["text"], prefix)
    except ValueError:
        return None
    text = prefix + part
    cuts = (*event.cuts[:start], *(len(prefix) + c for c in part_cuts))
    if not text.startswith(event.text) or cuts[: len(event.cuts)] != event.cuts:
        logger.warning("reprise : le segment de %s ne s'accorde pas avec sa locution",
                       event.speaker)
        return None
    return text, cuts


def _thoughts_until(notes, marker: Marker) -> list[tuple[int, int, list[str], bool]]:
    """Les pensées jusqu'au marqueur, comme une troncature les replie
    (`LlmParticipant._fold`, conception 7.4) : une pensée du silence du
    marqueur qui l'atteint garde ses ticks jusqu'à lui (le tick j passe à
    la frontière start + j + 1) et la fin du mot où il tombe — un mot
    commence à un tick qui commence par une espace ou un saut de ligne, ou
    après un texte qui finit par une espace (`PromptBuilder.word_end`) —,
    et elle est à finir : coupée, ou arrêtée au marqueur même (fin du
    silence, « arrêter de penser » : des actions à rejouer)."""
    kept = []
    for event_index, start, ticks, closed in notes:
        if event_index > marker.event_index:
            continue
        if event_index == marker.event_index:
            count = min(max(marker.boundary - start, 0), len(ticks))
            while (0 < count < len(ticks) and not ticks[count].startswith((" ", "\n"))
                   and not "".join(ticks[:count]).endswith(" ")):
                count += 1
            if start + len(ticks) >= marker.boundary:
                ticks, closed = ticks[:count], False
        if ticks:
            kept.append((event_index, start, list(ticks), closed))
    return kept
