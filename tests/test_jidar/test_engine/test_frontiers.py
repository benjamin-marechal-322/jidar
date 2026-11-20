"""Les requêtes humaines à la frontière du présent (spec I.6, II.5,
conception 4.2 et 4.4) : elles attendent que la frontière soit résolue ;
une coupure humaine clôt sa frontière ; une action qui arrive à une
frontière où une fin est déjà inscrite est arbitrée contre elle."""


import pytest

from jidar.engine import MessagesReceived
from jidar.protocol import Completion, CompletionResult, RejectReason, TextTicks
from jidar.transcript import AnnotationType, EndCause, EventEnd, EventType, Marker
from test_jidar.test_engine.helpers import (
    Action,
    Op,
    act,
    annotations,
    at,
    human,
    kinds,
    llm,
    rejections,
    say,
    shape,
    table,
)

RAISE = AnnotationType.HAND_RAISE
GREETING_AND_MORE = "Bonjour, comment allez-vous ? Bien ?"
SLOW = 1.0  # Zorro met une seconde à répondre : la frontière 6 attend


def speakers(engine):
    return [e.speaker for e in engine.transcript.events if e.type is EventType.LOCUTION]


# --- les requêtes attendent que la frontière du présent soit résolue


def test_a_human_cut_waits_for_the_settlement_of_its_frontier():
    # le lot ]5, 10] est en cours quand le présent atteint (0, 6) : la prise de
    # parole de Benjamin reste en file, sans rien changer au transcript
    benjamin = human("benjamin", at(0, 6, act(Action.TAKE_FLOOR)))
    engine, pilot = table([benjamin], [llm("zorro")], latencies={"zorro": SLOW})
    pilot.run(until=1.9)
    assert engine.transcript.present == Marker(0, 6)
    assert len(engine.transcript) == 1
    assert engine.transcript.event(0).end is None
    pilot.run(until=3.0)
    assert engine.transcript.event(0).duration_ticks == 6
    assert engine.transcript.event(0).end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
    assert speakers(engine) == ["benjamin"]


def test_an_llm_cut_yields_to_a_waiting_human_cut_and_an_insertion_stays():
    # à la frontière 6, Zorro prend la parole et Yoko lève la main, pendant
    # que la prise de parole de Benjamin attend : la coupure humaine
    # l'emporte, de même priorité ; l'insertion est gardée
    benjamin = human("benjamin", at(0, 6, act(Action.TAKE_FLOOR)))
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(0, 6, Action.TAKE_FLOOR, {})])
    yoko = llm("yoko", actions=[(0, 6, Action.RAISE_HAND, {})])
    engine, pilot = table([benjamin], [zorro, yoko], latencies={"zorro": SLOW, "yoko": SLOW})
    pilot.run(until=3.0)
    assert engine.transcript.event(0).end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
    assert annotations(engine.transcript.event(0)) == [(6, RAISE, "yoko")]
    assert speakers(engine) == ["benjamin"]


def test_waiting_human_cuts_are_taken_in_turn():
    # les deux prises de parole attendent la frontière 6 ; celle de Benjamin
    # la clôt ; celle de Charlie attend la frontière 1 de la locution de
    # Benjamin, et la coupe
    benjamin = human("benjamin", at(0, 6, act(Action.TAKE_FLOOR)))
    charlie = human("charlie", at(0, 6, act(Action.TAKE_FLOOR)))
    engine, pilot = table([benjamin, charlie], [llm("zorro")], latencies={"zorro": SLOW})
    pilot.run(until=5.0)
    assert speakers(engine) == ["benjamin", "charlie"]
    assert engine.transcript.event(1).end == EventEnd(EndCause.TAKE_FLOOR, "charlie")


def test_an_llm_aside_goes_first_and_the_human_cut_waits():
    # le MJ Alice (LLM) déclenche un aparté avec Benjamin à la frontière 6,
    # où Benjamin prend la parole : l'aparté, plus prioritaire, a lieu ; la
    # prise de parole de Benjamin est traitée ensuite, dans l'aparté
    benjamin = human("benjamin", at(0, 6, act(Action.TAKE_FLOOR)))
    charlie = human("charlie", at(0, 6, act(Action.TAKE_FLOOR)))
    alice = llm(
        "alice", actions=[(0, 6, Action.ASIDE_START, {"participants": ["alice", "benjamin"]})]
    )
    engine, pilot = table([benjamin, charlie], [alice], latencies={"alice": SLOW})
    with_aside = 3.5
    pilot.run(until=with_aside)
    events = engine.transcript.events
    assert [e.type for e in events][:4] == [
        EventType.SILENCE,
        EventType.ASIDE_START,
        EventType.SILENCE,
        EventType.LOCUTION,
    ]
    assert events[0].end == EventEnd(EndCause.ASIDE_START, "alice")
    assert events[2].duration_ticks == 1  # Benjamin coupe le silence de l'aparté aussitôt
    # Charlie, absent, ne prend pas la parole
    assert speakers(engine) == ["benjamin"]


def absent_charlie_at_an_aside_frontier(action):
    # le MJ Alice (LLM, lent) mène un aparté avec Zorro, et pilote `action` à
    # la frontière 6 du silence ; Charlie, absent, prend la parole quand le
    # présent attend cette frontière
    alice = llm(
        "alice",
        actions=[(0, 4, Action.ASIDE_START, {"participants": ["alice", "zorro"]}), (2, 6, *action)],
    )
    charlie = human("charlie")
    engine, pilot = table([charlie], [alice, llm("zorro")], latencies={"alice": SLOW})
    instant = 0.0
    while engine.transcript.present != Marker(2, 6):
        instant += 0.05
        pilot.run(until=instant)
    request = charlie.send(act(Action.TAKE_FLOOR))
    charlie.relay.get_participant_messages()  # remise au moteur ci-dessous
    pilot._schedule(0.0, MessagesReceived((("charlie", request),)))
    pilot.run(until=instant + 3.0)
    return engine, charlie


@pytest.mark.parametrize(
    "action",
    [(Action.ASIDE_ADD, {"participant": "charlie"}), (Action.ASIDE_END, {})],
    ids=["ajout", "fin"],
)
def test_an_absent_is_refused_even_at_the_frontier_that_ends_his_absence(action):
    # Charlie est encore gelé à la frontière où l'aparté l'ajoute, ou prend
    # fin : sa prise de parole est refusée d'emblée (spec II.1)
    engine, charlie = absent_charlie_at_an_aside_frontier(action)
    assert rejections(charlie) == [RejectReason.FROZEN]
    assert "charlie" not in speakers(engine)


def test_the_text_waits_for_the_locution_to_open():
    # le texte de Benjamin part quand sa locution apparaît dans sa copie
    benjamin = human("benjamin", at(0, 6, act(Action.TAKE_FLOOR)), at(0, 6, say("Bonjour.")))
    engine, pilot = table([benjamin], [llm("zorro")], latencies={"zorro": SLOW})
    pilot.run(until=4.0)
    assert shape(engine.transcript)[1] == ("locution", "benjamin", "Bonjour.")


# --- une action à une frontière déjà décidée


def alice_says_bonjour(stop_at=(1, 2)):
    # « Bonjour. » : B|onj|our. — 4 ticks avec l'ouverture ; frontières entre
    # mots : 1 et 4
    return human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(*stop_at, act(Action.STOP_SPEAKING)),
    )


def test_a_gesture_at_a_natural_end_keeps_the_silence_that_follows():
    # Alice a fini, sa fin de parole envoyée avec son texte ; Benjamin lève
    # la main au milieu de « Bonjour. » : la première frontière permise est
    # la fin de la locution, déjà suivie de son silence. L'insertion laisse
    # la fin inscrite en place, et le silence est rouvert
    benjamin = human("benjamin", at(1, 2, act(Action.RAISE_HAND)))
    engine, pilot = table([alice_says_bonjour(stop_at=(1, 1)), benjamin])
    pilot.run(until=2.0)
    locution = engine.transcript.event(1)
    assert locution.end == EventEnd(EndCause.STOP_SPEAKING, "alice")
    assert annotations(locution) == [(4, RAISE, "benjamin")]
    assert engine.transcript.event(2).type is EventType.SILENCE


def test_an_llm_cut_prevails_over_a_natural_end_not_yet_diffused():
    # Alice a fini, sa fin de parole envoyée avec son texte ; Zorro prend la
    # parole à la fin de sa locution : la fin d'Alice, pas encore diffusée,
    # est retirée (spec I.2)
    zorro = llm("zorro", segments=[("Bonsoir.", True)], actions=[(1, 4, Action.TAKE_FLOOR, {})])
    alice = alice_says_bonjour(stop_at=(1, 1))
    engine, pilot = table([alice], [zorro], latencies={"zorro": 0.5})
    pilot.run(until=3.0)
    assert engine.transcript.event(1).end == EventEnd(EndCause.TAKE_FLOOR, "zorro")
    assert shape(engine.transcript)[2] == ("locution", "zorro", "Bonsoir.")
    assert Op.REMOVE_END in kinds(zorro)


def test_a_human_cut_prevails_over_an_llm_cut_at_its_frontier():
    # Zorro prend la parole à 7, réglé d'avance ; Benjamin la prend au
    # présent (0, 7), avant que la fin du silence soit diffusée
    benjamin = human("benjamin", at(0, 7, act(Action.TAKE_FLOOR)))
    zorro = llm(
        "zorro", segments=[("Pardon, une question.", True)], actions=[(0, 7, Action.TAKE_FLOOR, {})]
    )
    engine, pilot = table([benjamin], [zorro], latencies={"zorro": 0.05})
    pilot.run(until=2.0)
    assert engine.transcript.event(0).end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
    assert speakers(engine) == ["benjamin"]
    # ce que Zorro a dit n'a jamais été diffusé
    assert all(op.data[0] != "zorro" for op in benjamin.received if op.kind is Op.ADD_LOCUTION)


def test_two_cuts_of_one_human_are_taken_in_turn():
    # Alice prend la parole, puis commence un aparté pendant le même tick :
    # l'aparté coupe sa locution à sa frontière 1
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, act(Action.ASIDE_START, participants=["alice"])),
    )
    engine, pilot = table([alice])
    pilot.run(until=1.0)
    assert shape(engine.transcript)[1] == ("locution", "alice", "")
    assert engine.transcript.event(1).end == EventEnd(EndCause.ASIDE_START, "alice")
    assert engine.transcript.event(2).type is EventType.ASIDE_START


def test_starting_a_silence_prevails_over_a_natural_end():
    # Zorro termine sa locution (dernier segment), puis, sur le lot qui
    # contient sa fin, commence un silence à la même frontière : une
    # coupure l'emporte sur une fin naturelle (spec I.6)
    zorro = llm(
        "zorro",
        segments=[("Oui.", True)],
        actions=[(0, 4, Action.TAKE_FLOOR, {}), (1, 3, Action.START_SILENCE, {})],
    )
    engine, pilot = table([human("benjamin")], [zorro])
    pilot.run(until=2.0)
    assert shape(engine.transcript)[1] == ("locution", "zorro", "Oui.")
    assert engine.transcript.event(1).end == EventEnd(EndCause.START_SILENCE, "zorro")
    assert engine.transcript.event(2).type is EventType.SILENCE


# --- les absents d'un aparté


def test_an_absent_cannot_take_the_floor_but_his_gesture_waits():
    # Benjamin, absent, demande la parole et lève la main dès qu'il voit
    # l'aparté commencer (sa copie n'a pas le silence de l'aparté) : la prise
    # de parole est refusée ; la main est inscrite à la première frontière
    # après l'aparté
    alice = human(
        "alice",
        at(0, 4, act(Action.ASIDE_START, participants=["alice"])),
        at(2, 6, act(Action.ASIDE_END)),
    )
    benjamin = human(
        "benjamin", at(1, 1, act(Action.TAKE_FLOOR)), at(1, 1, act(Action.RAISE_HAND))
    )
    engine, pilot = table([alice, benjamin], [llm("zorro")])
    pilot.run(until=3.0)
    assert rejections(benjamin) == [RejectReason.FROZEN]
    assert [e.type for e in engine.transcript.events][1:5] == [
        EventType.ASIDE_START,
        EventType.SILENCE,
        EventType.ASIDE_END,
        EventType.SILENCE,
    ]
    assert engine.transcript.event(2).annotations == {}
    assert annotations(engine.transcript.event(4)) == [(1, RAISE, "benjamin")]
    assert speakers(engine) == []


# --- fins de locution et gestes à la frontière du présent


def test_a_cut_against_a_finished_locution_whatever_the_order():
    # pendant le dernier tick d'Alice arrivent sa fin de parole et la prise de
    # parole de Benjamin, dans un ordre ou dans l'autre : Benjamin coupe la
    # locution à sa fin (spec I.6 : une fin de locution ne clôt pas la
    # frontière)
    def play(alice_first):
        alice = alice_says_bonjour(stop_at=(1, 4))
        benjamin = human("benjamin", at(1, 4, act(Action.TAKE_FLOOR)))
        engine, pilot = table([alice, benjamin] if alice_first else [benjamin, alice])
        pilot.run(until=2.0)
        return engine

    for alice_first in (True, False):
        engine = play(alice_first)
        assert engine.transcript.event(1).end == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
        assert speakers(engine) == ["alice", "benjamin"]


def test_taking_the_floor_back_cancels_an_end_not_yet_diffused():
    # Alice transmet tout, termine, puis reprend la parole avant que sa fin
    # soit diffusée : sa locution continue, et la suite de son texte s'y
    # ajoute (spec II.1)
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour, comment allez-vous ?")),
        at(1, 2, act(Action.STOP_SPEAKING)),
        at(1, 3, act(Action.TAKE_FLOOR)),
        at(1, 3, say("Bien ?")),
        at(1, 14, act(Action.STOP_SPEAKING)),
    )
    engine, pilot = table([alice])
    pilot.run(until=3.0)
    assert shape(engine.transcript)[1] == ("locution", "alice", GREETING_AND_MORE)
    assert engine.transcript.event(1).end == EventEnd(EndCause.STOP_SPEAKING, "alice")
    assert speakers(engine) == ["alice"]


def test_gestures_around_a_taking_back_are_inscribed_together():
    # à la frontière de la fin d'Alice, la file contient, dans cet ordre : la
    # main levée de Benjamin, la reprise de parole d'Alice, la main baissée
    # de Benjamin. Les gestes sont inscrits ensemble, à la fin du traitement
    # de la frontière : ils ne laissent pas de trace
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 2, act(Action.STOP_SPEAKING)),
    )
    benjamin = human("benjamin")
    engine, pilot = table([alice, benjamin])
    pilot.run(until=0.55)  # pendant le dernier tick d'Alice, diffusé
    assert engine.transcript.present == Marker(1, 4)
    messages = []
    for who, message in [
        (benjamin, act(Action.RAISE_HAND)),
        (alice, act(Action.TAKE_FLOOR)),
        (benjamin, act(Action.LOWER_HAND)),
    ]:
        messages.append((who.participant_id, who.send(message)))
        who.relay.get_participant_messages()  # remis au moteur ci-dessous, dans l'ordre
    pilot._schedule(0.0, MessagesReceived(tuple(messages)))
    pilot.run(until=1.5)
    assert engine.transcript.event(1).end is None  # Alice a repris la parole
    assert annotations(engine.transcript.event(1)) == []
    assert all(op.kind is not Op.ADD_ANNOTATION for op in benjamin.received)


def test_a_cut_settled_at_the_present_frontier_keeps_the_floor_until_diffused():
    # Benjamin prend la parole deux fois (un double clic), puis transmet son
    # texte et termine ; la seconde prise de parole attend la frontière
    # suivante, la première de sa locution. Zorro, lent, y prend la parole :
    # sa coupure est réglée quand le présent l'atteint. Benjamin a la parole
    # jusqu'à ce qu'elle soit diffusée, comme derrière une coupure anticipée :
    # sa seconde prise de parole est irrecevable, son texte est gardé puis
    # jeté, sa fin de parole est sans effet
    benjamin = human(
        "benjamin",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(0, 4, act(Action.STOP_SPEAKING)),
    )
    zorro = llm("zorro", segments=[("Bonsoir.", True)], actions=[(1, 1, Action.TAKE_FLOOR, {})])
    engine, pilot = table([benjamin], [zorro], latencies={"zorro": SLOW})
    pilot.run(until=4.0)
    assert engine.transcript.event(1).end == EventEnd(EndCause.TAKE_FLOOR, "zorro")
    assert speakers(engine) == ["benjamin", "zorro"]
    assert rejections(benjamin) == [RejectReason.ALREADY_SPEAKING]
    completions = {r.request: r.completion for r in benjamin.replies if r.completion}
    assert completions[3] == Completion(CompletionResult.DONE, TextTicks(0, 3, 3))
    assert completions[4] == Completion(CompletionResult.NO_EFFECT)


class Years:
    """Un convertisseur de nombres qui dépend du contexte, et le note."""

    def __init__(self):
        self.contexts = []

    def convert(self, number, context):
        self.contexts.append(context)
        return "dix-neuf cent" if "né en" in context else "mille neuf cents"


def alice_born_in(converter, *others):
    # Zorro coupe Alice à la fin de « Je suis né en », par anticipation ;
    # elle ajoute « 1900 », gardé derrière la coupure
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Je suis né en")),
        at(1, 5, say(" 1900")),
    )
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(1, 8, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice, *others], [zorro], number_converter=converter)
    pilot.run(until=5.0)
    return engine, alice


def test_a_kept_text_is_normalized_once_in_the_context_of_its_locution():
    # Benjamin lève la main avant la coupure, qui est jetée : le texte gardé
    # rejoint la locution, tel qu'il a été normalisé à son arrivée, dans le
    # contexte de la locution (conception 2.3)
    years = Years()
    engine, alice = alice_born_in(years, human("benjamin", at(1, 5, act(Action.RAISE_HAND))))
    assert shape(engine.transcript)[1] == ("locution", "alice", "Je suis né en dix-neuf cent")
    assert years.contexts == ["Je suis né en 1900"]


def test_a_kept_text_thrown_away_counts_its_ticks_in_context():
    # la coupure est diffusée : le texte gardé est jeté, et ses ticks sont
    # ceux de « dix-neuf cent » (5), pas de « mille neuf cents »
    years = Years()
    engine, alice = alice_born_in(years)
    assert speakers(engine) == ["alice", "zorro"]
    completions = {r.request: r.completion for r in alice.replies if r.completion}
    assert completions[3] == Completion(CompletionResult.DONE, TextTicks(0, 5, 5))
    assert years.contexts == ["Je suis né en 1900"]


def test_a_human_cut_before_an_anticipated_cut_throws_the_kept_text_away():
    # Benjamin prend la parole au présent, avant la coupure de Zorro : il
    # coupe Alice plus tôt, et le texte qu'elle avait gardé est jeté
    years = Years()
    engine, alice = alice_born_in(years, human("benjamin", at(1, 5, act(Action.TAKE_FLOOR))))
    assert speakers(engine) == ["alice", "benjamin"]
    completions = {r.request: r.completion for r in alice.replies if r.completion}
    assert completions[3] == Completion(CompletionResult.DONE, TextTicks(0, 5, 5))


def test_a_gesture_undone_in_the_same_tick_leaves_no_trace():
    # Benjamin lève puis baisse la main pendant le même tick de silence :
    # l'état déclaré n'a pas changé quand la frontière est traitée
    benjamin = human(
        "benjamin", at(0, 4, act(Action.RAISE_HAND)), at(0, 4, act(Action.LOWER_HAND))
    )
    engine, pilot = table([benjamin])
    pilot.run(until=1.0)
    assert engine.transcript.event(0).annotations == {}


def test_taking_the_floor_back_cancels_an_end_kept_behind_an_anticipated_cut():
    # Zorro coupe Alice à la fin de son texte, par anticipation : sa fin de
    # parole est gardée derrière la coupure. Alice reprend la parole : la fin
    # gardée est annulée, et ce qu'elle transmet est gardé. Benjamin lève la
    # main avant la coupure, qui est jetée : Alice continue
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour, comment allez-vous ?")),
        at(1, 1, act(Action.STOP_SPEAKING)),
        at(1, 5, act(Action.TAKE_FLOOR)),
        at(1, 5, say("Bien ?")),
        at(1, 14, act(Action.STOP_SPEAKING)),
    )
    benjamin = human("benjamin", at(1, 6, act(Action.RAISE_HAND)))
    zorro = llm("zorro", segments=[("Pardon.", True)], actions=[(1, 11, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=5.0)
    assert shape(engine.transcript)[1] == ("locution", "alice", GREETING_AND_MORE)
    assert engine.transcript.event(1).end == EventEnd(EndCause.STOP_SPEAKING, "alice")
    assert annotations(engine.transcript.event(1)) == [(7, RAISE, "benjamin")]
    assert speakers(engine) == ["alice"]
