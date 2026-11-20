"""Des parties tirées au hasard, et les invariants du moteur : humains et
LLM agissent au hasard — actions valides ou non —, le moteur ne lève
aucune exception, et ce que chacun reçoit reste cohérent avec le
transcript du moteur."""

import random

import pytest

from jidar.engine import ApplyToSpeculative, MessagesReceived, SendToReactive
from jidar.engine.actions import is_frozen
from jidar.participants import ScriptedReactiveParticipant, ScriptedSpeculativeParticipant
from jidar.protocol import (
    Action,
    EngineMessageType,
    Interruption,
    LlmSegment,
    Outcome,
    ReactiveParticipantRelay,
)
from jidar.transcript import EventType
from test_jidar.test_engine.helpers import PEOPLE, act, say, table

WORDS = ["bonjour", "alors", "oui", "non", "peut-être", "la", "porte", "est", "fermée", "!"]
HUMANS = ["alice", "benjamin", "charlie"]
LLMS = ["zorro", "yoko"]
PLAYERS = ["benjamin", "charlie", "zorro", "yoko"]
GESTURES = [
    Action.RAISE_HAND,
    Action.LOWER_HAND,
    Action.REQUEST_ASIDE,
    Action.CANCEL_ASIDE_REQUEST,
]


def words(rng, n):
    return " ".join(rng.choice(WORDS) for _ in range(n))


def aside_action(rng, everyone):
    """Une action d'aparté tirée au hasard, de charge utile bien formée."""
    match rng.randrange(4):
        case 0:
            members = rng.sample(everyone, rng.randrange(1, len(everyone)))
            return Action.ASIDE_START, {"participants": sorted(set(members) | {"alice"})}
        case 1:
            return Action.ASIDE_ADD, {"participant": rng.choice(everyone)}
        case 2:
            return Action.ASIDE_REMOVE, {"participant": rng.choice(everyone)}
        case _:
            return Action.ASIDE_END, {}


class RandomHuman(ScriptedReactiveParticipant):
    """Un humain qui agit au hasard, à chaque pompe du relais, avec la
    probabilité `rate`. Le pilote pompe les relais à chaque message du
    moteur, sans faire avancer le temps : avec une probabilité forte, les
    humains enverraient des requêtes sans fin au même instant."""

    def __init__(self, participant_id, rng, rate):
        super().__init__(ReactiveParticipantRelay(), participant_id, PEOPLE)
        self._rng, self._rate = rng, rate

    def step(self):
        super().step()
        rng = self._rng
        # tout son texte achevé, il doit agir : sinon la partie attendrait
        # indéfiniment son texte, le relais n'étant pompé qu'au fil des
        # messages du moteur
        must_act = self.has_floor and not self._texts_in_flight()
        if not must_act and rng.random() > self._rate:
            return
        if self.has_floor:
            match rng.randrange(6):
                case 0 | 1 as choice:
                    end = Action.STOP_SPEAKING if choice == 0 else Action.START_SILENCE
                    self.send(act(end))
                    if rng.random() < 0.3:
                        self.send(act(Action.TAKE_FLOOR))  # se ravise : reprise
                case _:
                    self.send(say(words(rng, rng.randrange(1, 4))))
            return
        match rng.randrange(8):
            case 0 | 1 | 2:
                self.send(act(Action.TAKE_FLOOR))
            case 3 if self.participant_id == "alice":
                kind, payload = aside_action(rng, PLAYERS)
                self.send(act(kind, **payload))
            case 4:
                self.send(say(words(rng, 2)))  # hors tour : irrecevable
            case _:
                self.send(act(rng.choice(GESTURES)))

    def _texts_in_flight(self):
        """Ses textes envoyés et pas encore achevés (ou refusés)."""
        texts = {m.seq for m in self.sent if m.type.value == "locution"}
        answered = {
            r.request for r in self.replies if r.outcome in (Outcome.COMPLETED, Outcome.REJECTED)
        }
        return bool(texts - answered)


class RandomLlm(ScriptedSpeculativeParticipant):
    """Un LLM qui agit au hasard : actions proposées dans le lot ou non,
    valides ou non ; segments de quelques mots, le dernier au hasard."""

    def __init__(self, participant_id, rng):
        super().__init__(participant_id, PEOPLE)
        self._rng = rng

    def generate(self, request_id=None):
        self._generates += 1
        rng = self._rng
        final = rng.random() < 0.3
        if final and rng.random() < 0.2:
            return LlmSegment("", True)
        text = words(rng, rng.randrange(1, 5))
        event = self.replica.event(len(self.replica) - 1)
        return LlmSegment(" " + text if event.text else text, final)

    def ask(self, event_index, start, end, request_id=None):
        rng = self._rng
        self._asks.append((event_index, start, end))
        actions = []
        for _ in range(rng.choice([0, 0, 0, 1, 2])):
            boundary = rng.randrange(start + 1, end + 2)  # parfois hors du lot
            kind = rng.choice([Action.TAKE_FLOOR, Action.START_SILENCE, *GESTURES])
            payload = {}
            # le MJ pilote des apartés ; d'un joueur, l'action est invalide
            if rng.random() < (0.3 if self.participant_id == "alice" else 0.03):
                kind, payload = aside_action(rng, PLAYERS)
            actions.append(Interruption(boundary, kind, payload))
        return actions


def play(seed, until=25.0, llm_game_master=False):
    """Une partie : Alice, MJ, est humaine, ou un LLM qui mène des apartés."""
    rng = random.Random(seed)
    human_ids, llm_ids = (HUMANS[1:], ["alice", *LLMS]) if llm_game_master else (HUMANS, LLMS)
    humans = [RandomHuman(pid, random.Random(rng.random()), rate=0.04) for pid in human_ids]
    llms = [RandomLlm(pid, random.Random(rng.random())) for pid in llm_ids]
    latencies = {pid: rng.choice([0.0, 0.05, 0.3]) for pid in llm_ids}
    engine, pilot = table(humans, llms, latencies=latencies, seed=seed)
    pilot.run(until=until)
    return engine, pilot, humans, llms


def human_view(engine, participant_id):
    """Ce que le transcript du moteur a diffusé à un humain : chaque événement
    jusqu'au présent, réduit à ce qui est diffusé, ou rien s'il ne le voit
    pas — `(type, locuteur, texte, durée, fin diffusée)`."""
    transcript, present = engine.transcript, engine.transcript.present
    view = []
    for index in range(present.event_index + 1):
        event = transcript.event(index)
        if not transcript.projects_to(event, participant_id):
            view.append(None)
            continue
        if index == present.event_index:
            boundary = present.boundary
            text = event.text
            if event.type is EventType.LOCUTION:
                text = event.text[: event.cuts[boundary - 1]]
            view.append((event.type, event.speaker, text, boundary, None))
        else:
            view.append((event.type, event.speaker, event.text, event.duration_ticks, event.end))
    return view


def replica_view(replica):
    return [
        None
        if event.type is EventType.SKIP
        else (event.type, event.speaker, event.text, event.duration_ticks, event.end)
        for event in replica.events
    ]


# cent parties de 25 secondes : quelques secondes en temps virtuel ; la
# graine 5, entre autres, a trouvé un défaut (une prise de parole humaine à la
# frontière d'une coupure LLM réglée au présent)
@pytest.mark.parametrize("llm_game_master", [False, True])
@pytest.mark.parametrize("seed", range(100))
def test_random_games_keep_the_invariants(seed, llm_game_master):
    until = 25.0
    engine, pilot, humans, llms = play(seed, until, llm_game_master)
    transcript = engine.transcript
    received = {}  # (participant, n° de requête) → instant de réception
    for time, signal in pilot.log:
        if isinstance(signal, MessagesReceived):
            for pid, message in signal.messages:
                received.setdefault((pid, message.seq), time)
    for human in humans:
        pid = human.participant_id
        # la copie d'un humain : exactement ce qui lui a été diffusé
        assert replica_view(human.replica) == human_view(engine, pid)
        # ses messages : numérotés sans trou
        seqs = [
            c.message.seq
            for _, c in pilot.commands
            if isinstance(c, SendToReactive) and c.participant_id == pid
        ]
        assert seqs == list(range(1, len(seqs) + 1))
        assert human.errors == []
        # au plus une réponse de chaque sorte par requête, un achèvement
        # seulement après « recevable »
        seen = {}
        for reply in human.replies:
            outcomes = seen.setdefault(reply.request, [])
            assert reply.outcome not in outcomes
            if reply.outcome is Outcome.COMPLETED:
                assert outcomes == [Outcome.ACCEPTED]
            if reply.outcome is Outcome.REJECTED:
                assert outcomes == []
            outcomes.append(reply.outcome)
        assert set(seen) <= {m.seq for m in human.sent}
        # toute requête reçue reçoit à temps sa réponse finale — sauf le geste
        # d'un absent, en attente de la fin de son absence
        frozen = is_frozen(transcript, pid, transcript.present)
        requests = {m.seq: m for m in human.sent}
        for (author, seq), time in received.items():
            if author != pid or time >= until - 8:
                continue
            message = requests[seq]
            gesture = message.type.value == "action" and message.data.kind in GESTURES
            if not (frozen and gesture):
                final = seen.get(seq, [])[-1:]
                assert final in ([Outcome.COMPLETED], [Outcome.REJECTED]), (seq, time)
        # les opérations reçues ne défont jamais rien (contrôlé à la
        # construction des messages)
        assert all(
            c.message.type is not EngineMessageType.OPERATION
            or c.message.data.kind.name not in ("TRUNCATE", "REMOVE_END", "REMOVE_ANNOTATION")
            for _, c in pilot.commands
            if isinstance(c, SendToReactive)
        )
    for llm in llms:
        # les opérations encore en file derrière une demande en cours
        # rejoignent la copie (le pilote les lui transmettra dans l'ordre)
        for job in pilot._lanes[llm.participant_id].jobs:
            if isinstance(job, ApplyToSpeculative):
                llm.apply(job.operation)
        # la copie d'un LLM : tout le transcript du moteur, futur anticipé
        # compris, ou un slot vide pour ce qu'il ne voit pas
        expected = [
            (e.type, e.speaker, e.text, e.duration_ticks, e.end)
            if transcript.projects_to(e, llm.participant_id)
            else None
            for e in transcript.events
        ]
        assert replica_view(llm.replica) == expected
