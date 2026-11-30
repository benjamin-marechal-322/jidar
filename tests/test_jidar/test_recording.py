"""L'enregistrement d'une partie (conception 8), avec le double du service."""

import gzip
import json
import logging
import random
import threading
import types

import pytest

from jidar import recording
from jidar.engine import Engine, EngineConfig, UniformArbitration, VirtualPilot
from jidar.inference import FakeInferenceService
from jidar.participants import HumanScriptStep, ScriptedReactiveParticipant
from jidar.participants.llm import LlmParticipant
from jidar.participants.llm.prompt import Thought
from jidar.protocol import (
    Action,
    ParticipantAction,
    ParticipantMessage,
    ParticipantMessageType,
    ReactiveParticipantRelay,
    ReplicaOperation,
    ReplicaOperationKind,
    RequestCancelled,
)
from jidar.protocol.history import history_operations, rebuild
from jidar.recording import (
    GameRecorder,
    RecordedParticipant,
    common_prefix,
    common_suffix,
    thought_notes,
)
from jidar.transcript import EndCause, EventType, Marker, Transcript, render_overview
from test_jidar.test_engine.helpers import PEOPLE
from test_jidar.test_engine.test_random_games import WORDS, RandomHuman
from test_jidar.test_participants.test_llm.helpers import make_participants
from test_jidar.test_participants.test_llm.test_participant import sheet  # noqa: F401


def prompt_texts(series):
    """Les textes des prompts d'une série, comme la visionneuse les refait :
    le texte entier, ou une différence avec le précédent."""
    texts, previous = [], ""
    for output in series:
        prompt = output["prompt"]
        if "text" in prompt:
            previous = prompt["text"]
        else:
            start, end, middle = prompt["diff"]
            previous = previous[:start] + middle + previous[len(previous) - end:]
        texts.append(previous)
    return texts


def read(path):
    with gzip.open(path, "rt", encoding="utf-8") as source:
        return json.load(source)


# --- textes -----------------------------------------------------------------


def test_common_prefix_and_suffix():
    a, b = "x" * 1000 + "abc" + "y" * 600, "x" * 1000 + "abd" + "y" * 600
    assert common_prefix(a, b) == 1002
    assert common_prefix((1, 2, 3), (1, 2)) == 2
    assert common_suffix(a, b, len(a)) == 600
    assert common_suffix("aaaa", "aaaa", 1) == 1  # pas au-delà de la limite


class SentencePieceLike(FakeInferenceService):
    """Un double dont la détokenisation retire l'espace de tête du texte,
    comme un tokenizer SentencePiece."""

    def detokenize(self, tokens):
        return super().detokenize(tokens).removeprefix(" ")


def test_a_series_rebuilds_each_text_from_the_previous():
    service = SentencePieceLike()
    texts = recording._Texts(service)
    series = recording._Series(service, texts)
    one = service.tokenize(" Bonjour à tous, dit Alice.")
    two = service.tokenize(" Bonjour à tous, dit Zorro en riant.")
    assert series.advance(one) == (0, "Bonjour à tous, dit Alice.")
    c, tail = series.advance(two)
    assert "Bonjour à tous, dit Alice."[:c] + tail == "Bonjour à tous, dit Zorro en riant."
    assert texts.piece(service.tokenize(" riant.")[0]) == " riant."


class Shouting(FakeInferenceService):
    """Un double dont la détokenisation n'est pas un simple collage : un
    texte qui finit par « ! » est mis en capitales, d'un bout à l'autre."""

    def detokenize(self, tokens):
        text = super().detokenize(tokens)
        return text.upper() if text.endswith("!") else text


def test_a_wrong_rebuild_is_caught_by_the_check(monkeypatch, caplog):
    monkeypatch.setattr(recording, "VERIFY_EVERY", 1)
    service = Shouting()
    series = recording._Series(service, recording._Texts(service))
    series.advance(service.tokenize("a b c d e f"))
    with caplog.at_level(logging.WARNING, logger="jidar.recording"):
        c, tail = series.advance(service.tokenize("a b c d e f g !"))
    assert "a b c d e f"[:c] + tail == "A B C D E F G !"
    assert "mal reconstitué" in caplog.text
    # la série n'est plus calculée par morceaux : tout est détokenisé
    calls = []
    detokenize = service.detokenize
    service.detokenize = lambda tokens: calls.append(len(tokens)) or detokenize(tokens)
    series.advance(service.tokenize("a b c d e f g h !"))
    assert calls == [9]


def test_the_first_prompts_of_a_series_are_checked(monkeypatch, caplog):
    service = Shouting()
    series = recording._Series(service, recording._Texts(service))
    series.advance(service.tokenize("a b c d e f"))
    with caplog.at_level(logging.WARNING, logger="jidar.recording"):
        series.advance(service.tokenize("a b c d e f g !"))  # le 2e, vérifié d'office
    assert "mal reconstitué" in caplog.text


# --- les appels ---------------------------------------------------------------


class StubParticipant:
    """Un participant qui trace une sortie par appel, et lève l'annulation
    sur demande."""

    participant_id = "zorro"

    def __init__(self):
        self.trace = None
        self.cancel_next = False
        self.applied = []

    def ask(self, event_index, start, end, request_id=None):
        self.trace({"kind": "decision", "event_index": event_index, "boundary": start + 1})
        if self.cancel_next:
            raise RequestCancelled()
        return []

    def apply(self, operation):
        self.applied.append(operation)


class StubRecorder:
    def __init__(self):
        self.items = []

    def _submit(self, item):
        self.items.append(item)


def test_the_trace_of_a_cancelled_call_is_dropped():
    stub, recorder = StubParticipant(), StubRecorder()
    wrapped = RecordedParticipant(stub, recorder)
    wrapped.ask(0, 1, 6)
    stub.cancel_next = True
    with pytest.raises(RequestCancelled):
        wrapped.ask(0, 6, 11)
    truncation = ReplicaOperation(ReplicaOperationKind.TRUNCATE, (Marker(0, 3),))
    wrapped.apply(truncation)
    assert recorder.items == [
        ("records", "zorro", [{"kind": "decision", "event_index": 0, "boundary": 2}]),
        ("truncate", "zorro", Marker(0, 3)),
    ]
    assert stub.applied == [truncation]


def test_a_truncation_drops_what_follows_it():
    entry = recording._Entry
    decision, speech = entry("decision", 2, 5, {}, (0, "")), entry("speech", 2, 5, {}, (0, ""))
    assert not decision.after(Marker(2, 5)) and speech.after(Marker(2, 5))
    assert decision.after(Marker(2, 4)) and not speech.after(Marker(2, 6))
    assert decision.after(Marker(1, 9)) and not decision.after(Marker(3, 0))


def test_a_real_participant_cancelled_in_its_call_leaves_no_trace(sheet):  # noqa: F811
    service = FakeInferenceService(scorer=lambda text, candidates: {"1": 1.0})
    participant = LlmParticipant("zorro", make_participants(), service, sheet, "Profil.",
                                 rng=random.Random(0))
    recorder = StubRecorder()
    wrapped = RecordedParticipant(participant, recorder)
    wrapped.apply(ReplicaOperation(ReplicaOperationKind.ADD_SILENCE,
                                   (10, frozenset({"alice", "benjamin", "zorro"}))))
    wrapped.ask(0, 1, 3, request_id=1)
    service.gate.clear()
    failure = []

    def call():
        try:
            wrapped.ask(0, 3, 8, request_id=2)
        except RequestCancelled as error:
            failure.append(error)

    worker = threading.Thread(target=call)
    worker.start()
    assert service.waiting.wait(2)
    wrapped.cancel(2)
    worker.join(2)
    assert failure
    (item,) = recorder.items
    assert [r["boundary"] for r in item[2]] == [2, 3]


def test_a_thought_take_undone_by_stopping_is_dropped(sheet):  # noqa: F811
    """Arrêter de penser coupe la pensée sans troncature : la reprise qui
    partait au-delà n'a pas eu lieu ; celle d'avant, en partie."""
    def scorer(text, candidates):
        line = text.split("\n<agir>")[0].rsplit("\n", 1)[-1]
        return {"4": 1.0} if line in ("[Silence 0,2 s]", "[Zorro - pensée] m0 m1") else {"1": 1.0}

    service = FakeInferenceService(
        scorer=scorer, generator=lambda text: ("".join(f" m{i}" for i in range(20)), False))
    participant = LlmParticipant("zorro", make_participants(), service, sheet, "Profil.",
                                 rng=random.Random(0))
    recorder = GameRecorder(None, service, {"zorro": participant})
    (wrapped,) = recorder.wrap().values()
    wrapped.apply(ReplicaOperation(ReplicaOperationKind.ADD_SILENCE,
                                   (20, frozenset({"alice", "benjamin", "zorro"}))))
    wrapped.ask(0, 1, 9)
    recorder._drain()
    (thought,) = participant.thoughts
    assert (thought.start, thought.stop, thought.closed) == (3, 5, True)
    index = {(0, b): b - 1 for b in range(1, 22)}
    outputs = recorder._outputs("zorro", Marker(0, 21), index, participant.replica)
    recorder.close()
    assert [(t["frontier"], t["ticks"]) for t in outputs["thought"]] == [(2, [" m0", " m1", " m2"])]


def test_a_failing_output_is_logged_and_the_recording_goes_on(sheet, caplog):  # noqa: F811
    service = FakeInferenceService(scorer=lambda text, candidates: {"1": 1.0})
    participant = LlmParticipant("zorro", make_participants(), service, sheet, "Profil.",
                                 rng=random.Random(0))
    broken = types.SimpleNamespace(failing=False, tokenize=service.tokenize)
    broken.detokenize = lambda tokens: 1 / 0 if broken.failing else service.detokenize(tokens)
    recorder = GameRecorder(None, broken, {"zorro": participant})
    (wrapped,) = recorder.wrap().values()
    wrapped.apply(ReplicaOperation(ReplicaOperationKind.ADD_SILENCE,
                                   (10, frozenset({"alice", "benjamin", "zorro"}))))
    broken.failing = True
    with caplog.at_level(logging.ERROR, logger="jidar.recording"):
        wrapped.ask(0, 1, 3)
        recorder._drain()
    broken.failing = False
    wrapped.ask(0, 3, 5)
    recorder._drain()
    recorder.close()
    assert "sortie de zorro perdue" in caplog.text
    assert [e.boundary for e in recorder._traces["zorro"].entries] == [4, 5]


def test_prompts_are_written_as_differences_with_keyframes(monkeypatch):
    """Les différences portent sur la sortie écrite précédente, même si des
    sorties jetées sont entre elles ; le texte entier revient de loin en
    loin."""
    monkeypatch.setattr(recording, "KEYFRAME_EVERY", 2)
    recorder = GameRecorder.__new__(GameRecorder)
    texts = ["un deux", "un deux trois", "un trois", "un trois quatre", "zéro"]
    entries, previous = [], ""
    for n, text in enumerate(texts):
        c = common_prefix(previous, text)
        entries.append(recording._Entry("decision", 0, n + 1, {"n": n}, (c, text[c:]),
                                        dropped=n == 1))
        previous = text
    recorder._traces = {"zorro": recording._Trace(entries)}
    recorder._participants = {"zorro": types.SimpleNamespace(thoughts=[])}
    recorder._prelude = {}
    index = {(0, b): b - 1 for b in range(1, 6)}
    outputs = recorder._outputs("zorro", Marker(0, 5), index, None)["decision"]
    assert [o["n"] for o in outputs] == [0, 2, 3, 4]
    assert prompt_texts(outputs) == ["un deux", "un trois", "un trois quatre", "zéro"]
    assert ["text" in o["prompt"] for o in outputs] == [True, False, True, False]
    assert [o["frontier"] for o in outputs] == [0, 2, 3, 4]


# --- une partie -----------------------------------------------------------------


def zorro_game(sheet, tmp_path):  # noqa: F811
    """Alice demande, Zorro répond après un demi-seconde de silence
    (`test_with_engine`), enregistré."""
    people = make_participants()

    def scorer(text, candidates):
        lines = text.split("\n<agir>")[0].split("\n")
        after_alice = lines[-1] == "[Silence 0,5 s]" and lines[-2].startswith("[MJ Alice")
        return {"2": 0.9, " bof": 0.1} if after_alice else {"1": 0.9, "Hm": 0.1}

    def generator(text):
        prefill = text.rsplit("<reponse>\n", 1)[1].rsplit("\n", 1)[-1]
        full = "[Zorro parle] Je frappe à la porte."
        return (full[len(prefill):], True) if full.startswith(prefill) else ("", True)

    service = FakeInferenceService(scorer=scorer, generator=generator)
    zorro = LlmParticipant("zorro", people, service, sheet, "Profil.", rng=random.Random(0))
    step = HumanScriptStep
    alice = ScriptedReactiveParticipant(ReactiveParticipantRelay(), "alice", people, [
        step(Marker(0, 3), ParticipantMessage(ParticipantMessageType.ACTION,
                                              ParticipantAction(Action.TAKE_FLOOR))),
        step(Marker(0, 3), ParticipantMessage(ParticipantMessageType.LOCUTION,
                                              "Que faites-vous ?")),
        step(Marker(1, 1), ParticipantMessage(ParticipantMessageType.ACTION,
                                              ParticipantAction(Action.STOP_SPEAKING))),
    ])
    engine = Engine(people, reactive_ids=["alice"], speculative_ids=["zorro"],
                    config=EngineConfig(silence_block=10, lot_size=5),
                    arbitration=UniformArbitration(0))
    recorder = GameRecorder(engine, service, {"zorro": zorro}, meta={"graine": 0})
    pilot = VirtualPilot(engine, reactive={"alice": alice}, speculative=recorder.wrap())
    pilot.run(until=8.0)
    path = tmp_path / "partie.json.gz"
    recorder.write(path)
    recorder.close()
    return engine, service, read(path)


def test_the_recording_of_a_game(sheet, tmp_path):  # noqa: F811
    engine, service, data = zorro_game(sheet, tmp_path)
    assert (data["format"], data["version"], data["meta"]) == ("jidar-partie", 1, {"graine": 0})
    assert data["participants"] == [
        {"id": "alice", "name": "MJ Alice", "role": "game_master", "llm": False},
        {"id": "benjamin", "name": "Benjamin", "role": "player", "llm": False},
        {"id": "zorro", "name": "Zorro", "role": "player", "llm": True},
    ]
    present = engine.transcript.present
    frontiers = data["frontiers"]
    assert frontiers[-1][:2] == [present.event_index, present.boundary]
    assert frontiers[0] == [0, 1, 0.0] and frontiers[1] == [0, 2, 0.1]
    assert all(a[2] <= b[2] for a, b in zip(frontiers, frontiers[1:]))
    # quelqu'un agit : Alice prend la parole, puis se tait ; Zorro prend la parole
    alice = engine.transcript.event(1).duration_ticks
    assert [frontiers[f][:2] for f in data["actions"]][:3] == [[0, 3], [1, alice], [2, 6]]
    # la vue d'ensemble : le texte, morceau par morceau, jusqu'au présent
    text = "\n".join("".join(span[0] for span in line) for line in data["overview"])
    assert "[MJ Alice parle] Que faites-vous ?" in text
    assert "[Zorro parle] Je frappe à la porte." in text
    # jusqu'au présent : le silence en cours n'a pas encore sa durée anticipée
    whole = render_overview(engine.transcript)
    assert text.rsplit("\n", 1)[0] == whole.rsplit("\n", 1)[0]
    assert text.rsplit("\n", 1)[1] < whole.rsplit("\n", 1)[1]
    # l'en-tête d'un silence porte l'index de son événement
    headers = [line[0] for line in data["overview"] if len(line[0]) == 4]
    assert [h[0] for h in headers][:2] == ["[Silence 0,2 s]", "[Silence 0,5 s]"]
    assert [h[3] for h in headers][:2] == [0, 2]
    assert all(len(span) == 3 for line in data["overview"] for span in line[1:])
    zorro_spans = [span for line in data["overview"] for span in line if span[2] == "zorro"]
    assert zorro_spans and all(0 < span[1] <= len(frontiers) for span in zorro_spans)

    outputs = data["llm"]["zorro"]
    decisions = outputs["decision"]
    assert [d["frontier"] for d in decisions] == sorted({d["frontier"] for d in decisions})
    (spoke,) = [d for d in decisions if d["options"][d["action"]] == "parole"]
    assert spoke["expected"][:2] == [0.0, 0.9]
    (bof, p) = spoke["others"][0]
    assert data["vocabulary"][str(bof)] == " bof" and p == 0.1
    assert data["vocabulary"][str(spoke["digits"][1])] == "2"
    texts = prompt_texts(decisions)
    spoken = texts[decisions.index(spoke)]
    assert spoken.endswith("<reponse>\n") or "<agir>" in spoken
    assert "Que faites-vous ?\n[Silence 0,5 s]\n<agir>" in spoken
    assert all(t.startswith(service.detokenize(service.tokenize("<debut>"))) for t in texts)

    first, second = outputs["speech"]
    assert (first["text"], first["final"], first["taken"]) == ("Je frappe à", False, 3)
    assert first["raw_text"] == " Je frappe à" and first["reserve_text"] == " la"
    assert (second["text"], second["final"]) == (" la porte.", True)
    assert [data["vocabulary"][str(t)] for t in second["raw"]] == [" la", " porte."]
    one, two = prompt_texts(outputs["speech"])
    assert two == one + " Je frappe à"
    # le premier segment à l'ouverture de la locution, le second après lui
    (e1, b1, _), (e2, b2, _) = frontiers[first["frontier"]], frontiers[second["frontier"]]
    assert e1 == e2 and engine.transcript.event(e1).speaker == "zorro"
    event = engine.transcript.event(e1)
    assert b1 == 1 and event.text[: event.cuts[b2 - 1]] == "Je frappe à"


@pytest.mark.parametrize("seed", range(6))
def test_random_games_rebuild_each_prompt(seed, sheet, monkeypatch, caplog):  # noqa: F811
    """Le texte de chaque prompt, vérifié à chaque fois contre une
    détokenisation entière, n'est jamais mal reconstitué ; les sorties
    gardées vont dans l'ordre des frontières, une par frontière."""
    monkeypatch.setattr(recording, "VERIFY_EVERY", 1)
    with caplog.at_level(logging.WARNING, logger="jidar.recording"):
        engine, llms, recorder = random_game(seed, sheet, 20.0)
        data = recorder.build()
    recorder.close()
    assert "mal reconstitué" not in caplog.text
    check_outputs(data, engine, llms)


def random_game(seed, sheet, until, resume=None, path=None):  # noqa: F811
    """Une partie au hasard, enregistrée : trois humains et deux LLM sur le
    double du service ; reprise d'un enregistrement si `resume`."""
    rng = random.Random(seed)

    def scorer(text, candidates):
        if rng.random() < 0.85:
            return {"1": 0.9, " euh": 0.1}
        return {rng.choice("123456789"): 1.0}

    def generator(text):
        words = "".join(" " + rng.choice(WORDS) for _ in range(rng.randrange(8)))
        return words, rng.random() < 0.3

    service = FakeInferenceService(scorer=scorer, generator=generator)
    llms = {pid: LlmParticipant(pid, PEOPLE, service, sheet, "Profil.",
                                rng=random.Random(rng.random()))
            for pid in ["zorro", "yoko"]}
    if resume is not None:
        for pid, participant in llms.items():
            participant.restore_thoughts(resume.thoughts[pid])
    humans = [RandomHuman(pid, random.Random(rng.random()), rate=0.04)
              for pid in ["alice", "benjamin", "charlie"]]
    engine = Engine(PEOPLE, reactive_ids=[h.participant_id for h in humans],
                    speculative_ids=list(llms),
                    config=EngineConfig(silence_block=10, lot_size=5),
                    arbitration=UniformArbitration(seed),
                    past=resume.past if resume else None,
                    present=resume.marker if resume else None)
    recorder = GameRecorder(engine, service, llms, meta={"modele": "faux"}, resume=resume)
    pilot = VirtualPilot(engine, reactive={h.participant_id: h for h in humans},
                         speculative=recorder.wrap(),
                         latencies={pid: rng.choice([0.0, 0.05, 0.3]) for pid in llms})
    pilot.run(until=until)
    if path is not None:
        recorder.write(path)
    return engine, llms, recorder


def check_outputs(data, engine, llms):
    assert data["llm"]["zorro"]["decision"] and data["llm"]["yoko"]["decision"]
    transcript = engine.transcript
    for pid in llms:
        for series in data["llm"][pid].values():
            frontiers = [output["frontier"] for output in series]
            assert frontiers == sorted(set(frontiers))
            assert all(0 <= f < len(data["frontiers"]) for f in frontiers)
            prompt_texts(series)
        # les sorties gardées sont entrées dans la partie, au moins en partie
        for segment in data["llm"][pid]["speech"]:
            e, b, _ = data["frontiers"][segment["frontier"]]
            event = transcript.event(e)
            assert event.speaker == pid
            assert b < event.duration_ticks or not segment["text"].strip()
        stops = {(t.event_index, t.start): t.stop for t in llms[pid].thoughts}
        for take in data["llm"][pid]["thought"]:
            e, at, _ = data["frontiers"][take["frontier"]]
            assert at < stops[(e, take["start"])]


# --- la reprise -----------------------------------------------------------------


@pytest.mark.parametrize("seed", range(4))
def test_a_recorded_game_resumes_at_a_frontier(seed, sheet, tmp_path):  # noqa: F811
    """La partie reprend à une frontière : le passé est celui qu'une décision
    à cette frontière voit, les pensées sont coupées là, et le nouvel
    enregistrement recopie les sorties d'avant."""
    first = tmp_path / "partie.json.gz"
    engine, llms, recorder = random_game(seed, sheet, 15.0, path=first)
    recorder.close()
    old = recording.read(first)
    frontier = len(old["frontiers"]) // 2
    resume = recording.load_resume(first, frontier)
    marker = resume.marker
    assert [marker.event_index, marker.boundary] == old["frontiers"][resume.frontier][:2]
    expected = engine.transcript.core_until(engine.transcript.present)
    expected.rewind_to(marker)
    assert resume.past.events[:-1] == expected.events[:-1]
    last, kept = resume.past.event(len(resume.past) - 1), expected.event(len(expected) - 1)
    if last.type is EventType.LOCUTION:  # au milieu d'un mot : sa fin est gardée
        assert last.text.startswith(kept.text) and " " not in last.text[len(kept.text):]
        assert last.cuts[: len(kept.cuts)] == kept.cuts
    else:
        assert last == kept
    for pid, notes in resume.thoughts.items():  # au-delà du marqueur : la fin d'un mot
        for event_index, start, ticks, closed in notes:
            if event_index == marker.event_index:
                assert not any(t.startswith(" ") for t in ticks[marker.boundary - start:])

    second = tmp_path / "suite.json.gz"
    engine2, llms2, recorder2 = random_game(seed + 100, sheet, 8.0, resume=resume, path=second)
    recorder2.close()
    new = recording.read(second)
    n = resume.frontier
    assert new["frontiers"][:n] == old["frontiers"][:n]
    assert engine2.transcript.events[: len(resume.past) - 1] == resume.past.events[:-1]
    for pid in llms:
        for kind in ("decision", "thought", "speech"):
            before = [o for o in old["llm"][pid][kind] if o["frontier"] < n]
            assert new["llm"][pid][kind][: len(before)] == before
            assert all(o["frontier"] >= n for o in new["llm"][pid][kind][len(before):])
            prompt_texts(new["llm"][pid][kind])
    check_outputs(new, engine2, llms2)
    # les pensées passées restent telles quelles
    for pid, notes in resume.thoughts.items():
        before = [tuple(n[:2]) + (n[2], n[3]) for n in notes if n[0] < marker.event_index]
        after = [(e, s, t, c) for e, s, t, c in new["thoughts"][pid] if e < marker.event_index]
        assert after == before
    # sans frontière : la partie continue là où elle s'était arrêtée
    assert recording.load_resume(second).frontier == len(new["frontiers"]) - 1


def test_thoughts_are_cut_at_the_frontier_like_a_truncation():
    """Coupée à la fin du mot où tombe la frontière, une pensée reste à finir ;
    une pensée qui s'arrêtait à la frontière même — fin du silence, « arrêter
    de penser » — aussi : ces actions sont à rejouer."""
    notes = [[0, 2, [" a", " b"], True], [1, 3, [" c", " d", " e"], True], [1, 9, [" f"], True],
             [2, 1, [" g"], False]]
    assert recording._thoughts_until(notes, Marker(1, 5)) == [
        (0, 2, [" a", " b"], True), (1, 3, [" c", " d"], False)]
    word = [[1, 3, [" Il", " fau", "dr", "ait", " voir"], True]]
    assert recording._thoughts_until(word, Marker(1, 5)) == [
        (1, 3, [" Il", " fau", "dr", "ait"], False)]
    assert recording._thoughts_until([[1, 3, [" c", " d"], True]], Marker(1, 5)) == [
        (1, 3, [" c", " d"], False)]
    assert recording._thoughts_until([[1, 3, [" c"], True]], Marker(1, 5)) == [
        (1, 3, [" c"], True)]  # finie avant le marqueur
    # finie après le marqueur, dans le mot où il tombe : repliée, donc à finir
    assert recording._thoughts_until([[1, 3, [" Il", " fau", "drait"], True]], Marker(1, 5)) == [
        (1, 3, [" Il", " fau", "drait"], False)]


def test_an_old_recording_cannot_be_resumed(tmp_path):
    path = tmp_path / "vieux.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as out:
        json.dump({"format": "jidar-partie", "version": 1, "frontiers": []}, out)
    with pytest.raises(ValueError, match="d'avant la reprise"):
        recording.load_resume(path)


def word_tail(core, marker, speech=()):
    data = {"frontiers": [[0, b, 0.0] for b in range(1, 40)],
            "llm": {"alice": {"speech": list(speech)}}}
    return recording._word_tail(core, marker, data, Transcript(make_participants()))


def test_the_end_of_the_word_is_kept_when_the_locution_went_on():
    transcript = Transcript(make_participants())
    transcript.add_locution("alice", "Bonjour à tous")  # B|onj|our|·à|·t|ous
    core = rebuild(make_participants(), history_operations(transcript))
    assert word_tail(core, Marker(0, 2)) == ("onjour", (3, 6))
    assert word_tail(core, Marker(0, 4)) is None  # entre deux mots
    assert word_tail(core, Marker(0, 6)) == ("ous", (3,))


def test_the_end_of_a_word_cut_off_is_taken_from_the_segment():
    """Coupée au milieu d'un mot, une locution LLM retrouve la fin du mot
    dans le segment généré, recanonisé à la suite de ce qui le précédait."""
    transcript = Transcript(make_participants())
    transcript.add_locution("alice", "Bonjour à tous")
    transcript.delete_after(Marker(0, 3))  # « Bonj »
    transcript.end_event(EndCause.TAKE_FLOOR, "benjamin")
    core = rebuild(make_participants(), history_operations(transcript))
    segment = {"frontier": 0, "text": "Bonjour à tous"}
    assert word_tail(core, Marker(0, 3), [segment]) == ("our", (3,))
    assert word_tail(core, Marker(0, 3)) is None  # sans segment (un humain) : perdue
    wrong = {"frontier": 0, "text": "Bravo"}
    assert word_tail(core, Marker(0, 3), [wrong]) is None


def test_the_end_of_a_word_cut_off_further_is_taken_from_the_segment():
    """Coupée plus loin dans le même mot, la locution n'a qu'un début de mot
    au-delà du marqueur : la suite est dans le segment."""
    transcript = Transcript(make_participants())
    transcript.add_locution("alice", "Bonjour à tous")  # B|onj|our
    transcript.delete_after(Marker(0, 3))  # « Bonj », coupée en 3
    transcript.end_event(EndCause.TAKE_FLOOR, "benjamin")
    core = rebuild(make_participants(), history_operations(transcript))
    segment = {"frontier": 0, "text": "Bonjour à tous"}
    assert word_tail(core, Marker(0, 2), [segment]) == ("onjour", (3, 6))


def test_the_transcript_is_written_up_to_the_end_of_the_word_of_the_present():
    transcript = Transcript(make_participants())
    transcript.add_locution("alice", "Bonjour à tous")
    assert recording._word_end(transcript, Marker(0, 2)) == Marker(0, 4)
    assert recording._word_end(transcript, Marker(0, 4)) == Marker(0, 4)
    assert recording._word_end(transcript, Marker(-1, 0)) == Marker(-1, 0)


class _Thinker:
    """Un participant réduit à ses pensées, un texte par tick."""

    def __init__(self, *thoughts):
        self.thoughts = list(thoughts)

    def thought_ticks(self, thought):
        return [f"t{tick[0]}" for tick in thought.ticks]


def test_thought_notes_stop_at_the_present():
    """Une copie pense jusqu'à la fin du lot demandé, plus loin que le présent
    du moteur : la vue d'ensemble (celle du juge) n'en montre que ce qui a eu
    lieu ; sans présent, tout."""
    zorro = _Thinker(Thought.of(3, 2, [1, 2, 3, 4, 5], closed=True),
                     Thought.of(5, 0, [6, 7]))
    notes = thought_notes({"zorro": zorro}, Marker(3, 4))
    assert list(notes) == [3]
    note = notes[3][0]
    assert (note.start, note.ticks, note.closed) == (2, ("t1", "t2"), False)
    assert thought_notes({"zorro": zorro}, Marker(4, 0))[3][0].ticks == tuple(
        f"t{i}" for i in range(1, 6))
    assert sorted(thought_notes({"zorro": zorro})) == [3, 5]
