"""La fin des événements dans le moteur (spec I.2, conception 4.4) : chaque
coupure fixe la fin de ce qu'elle termine ; la fin naturelle vient du
locuteur."""

from jidar.transcript import EndCause, EventEnd, EventType, render_view
from test_jidar.test_engine.helpers import GREETING, Action, act, at, human, llm, say, shape, table


def end_of(engine, index):
    return engine.transcript.event(index).end


def test_a_human_cut_ends_the_locution_and_shows_in_the_views():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say(GREETING)),
        at(1, 10, act(Action.STOP_SPEAKING)),
    )
    benjamin = human("benjamin", at(1, 5, act(Action.TAKE_FLOOR)), at(1, 5, say("Pardon.")))
    zorro = llm("zorro")
    engine, pilot = table([alice, benjamin], [zorro])
    pilot.run(until=3.0)
    assert shape(engine.transcript)[1:3] == [
        ("locution", "alice", "Bonjour, c"),
        ("locution", "benjamin", "Pardon."),
    ]
    assert end_of(engine, 0) == EventEnd(EndCause.TAKE_FLOOR, "alice")
    assert end_of(engine, 1) == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
    cut = "[MJ Alice parle] Bonjour, c [Benjamin coupe la parole]"
    for participant in (alice, benjamin, zorro):
        assert cut in render_view(participant.replica, participant.participant_id)


def test_a_floor_taken_before_the_end_is_diffused_cuts_the_finished_locution():
    # cas 4 : Alice a fini, Benjamin prend la parole à la même frontière, avant
    # que la fin d'Alice soit diffusée : sa coupure l'emporte sur la fin
    # naturelle (spec I.2, conception 4.4)
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 4, act(Action.STOP_SPEAKING)),
    )
    benjamin = human("benjamin", at(1, 4, act(Action.TAKE_FLOOR)), at(1, 4, say("Salut !")))
    engine, pilot = table([alice, benjamin])
    pilot.run(until=2.0)
    assert end_of(engine, 1) == EventEnd(EndCause.TAKE_FLOOR, "benjamin")
    assert shape(engine.transcript)[2] == ("locution", "benjamin", "Salut !")


def test_a_human_pause_starts_a_silence_and_the_human_speaks_again():
    # l'interface constate l'inactivité d'Alice : elle commence un silence ;
    # quand Alice se remet à taper, l'interface redemande la parole
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Pourriez-vous")),
        at(1, 4, act(Action.START_SILENCE)),
        at(2, 5, act(Action.TAKE_FLOOR)),
        at(2, 5, say("oublier tout ça.")),
    )
    engine, pilot = table([alice])
    pilot.run(until=3.0)
    assert shape(engine.transcript)[1:4] == [
        ("locution", "alice", "Pourriez-vous"),
        ("silence", 5),
        ("locution", "alice", "oublier tout ça."),
    ]
    assert end_of(engine, 1) == EventEnd(EndCause.START_SILENCE, "alice")
    assert end_of(engine, 2) == EventEnd(EndCause.TAKE_FLOOR, "alice")
    assert "Pourriez-vous [MJ Alice s'interrompt]" in render_view(alice.replica, "alice")


def test_the_final_segment_is_the_natural_end_of_an_llm():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 4, act(Action.STOP_SPEAKING)),
    )
    zorro = llm("zorro", segments=[("Salut.", True)], actions=[(2, 7, Action.TAKE_FLOOR, {})])
    engine, pilot = table([alice], [zorro])
    pilot.run(until=3.0)
    assert end_of(engine, 2) == EventEnd(EndCause.TAKE_FLOOR, "zorro")
    assert end_of(engine, 3) == EventEnd(EndCause.STOP_SPEAKING, "zorro")
    assert engine.transcript.event(4).type is EventType.SILENCE


def test_an_insertion_keeps_the_natural_end_of_a_human_text():
    # Alice a déjà signalé sa fin quand Zorro lève la main au milieu de son
    # texte : la fin du texte est remise, avec la fin de la locution
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say(GREETING)),
        at(1, 2, act(Action.STOP_SPEAKING)),
    )
    zorro = llm("zorro", actions=[(1, 4, Action.RAISE_HAND, {})])
    engine, pilot = table([alice], [zorro], latencies={"zorro": 0.3})
    pilot.run(until=4.0)
    locution = engine.transcript.event(1)
    assert locution.text == GREETING
    assert locution.end == EventEnd(EndCause.STOP_SPEAKING, "alice")
    assert engine.transcript.event(2).type is EventType.SILENCE


def test_an_llm_insertion_reopens_a_finished_llm_locution():
    # Zorro avait fini (segment final) ; Yoko lève la main au milieu : la
    # suite est régénérée, et la locution reçoit de nouveau sa fin
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),
        at(0, 4, say("Bonjour.")),
        at(1, 4, act(Action.STOP_SPEAKING)),
    )
    zorro = llm(
        "zorro",
        segments=[("Je m'appelle Zorro.", True), (" Oui, Yoko ?", True)],
        actions=[(2, 7, Action.TAKE_FLOOR, {})],
    )
    yoko = llm("yoko", actions=[(3, 3, Action.RAISE_HAND, {})])
    engine, pilot = table([alice], [zorro, yoko])
    pilot.run(until=4.0)
    assert shape(engine.transcript)[3] == ("locution", "zorro", "Je Oui, Yoko ?")
    assert end_of(engine, 3) == EventEnd(EndCause.STOP_SPEAKING, "zorro")
