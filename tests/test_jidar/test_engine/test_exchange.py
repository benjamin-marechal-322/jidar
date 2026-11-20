"""L'exemple d'échange de la conception 3.7, rejoué en temps virtuel : Alice
(MJ) et Benjamin humains, Zorro LLM ; silence par blocs de 10 ticks, lots
de 5 ticks ; Zorro met 0,3 s à répondre."""

from jidar.engine import Ask, Cancel, Generate, SendToReactive
from jidar.protocol import EngineMessageType
from jidar.transcript import AnnotationType, Marker
from test_jidar.test_engine.helpers import Action, Op, act, at, human, llm, say, shape, table

ZORRO_SAYS = "Je m'appelle Zorro."


def play():
    alice = human(
        "alice",
        at(0, 4, act(Action.TAKE_FLOOR)),  # 2. Alice demande la parole
        at(0, 4, say("Bonjour !")),  # 3.
        at(1, 2, say(" Comment allez-vous ?")),  # 4. pendant la diffusion
        at(1, 3, act(Action.STOP_SPEAKING)),  # 6.
    )
    benjamin = human(
        "benjamin",
        at(3, 3, act(Action.TAKE_FLOOR)),  # 8. pendant la locution de Zorro
        at(3, 3, say("Enchanté.")),
    )
    zorro = llm(
        "zorro",
        segments=[(ZORRO_SAYS, True)],
        actions=[
            (1, 7, Action.RAISE_HAND, {}),  # 5. après « Comment »
            (2, 5, Action.TAKE_FLOOR, {}),  # 7. dans le silence
        ],
    )
    engine, pilot = table([alice, benjamin], [zorro], latencies={"zorro": 0.3})
    pilot.run(until=4.0)
    return engine, pilot, alice, benjamin, zorro


def zorro_operations(zorro, kind):
    return [op.data for op in zorro.received if op.kind is kind]


def test_the_exchange_unfolds_as_described():
    engine, pilot, alice, benjamin, zorro = play()
    # les demandes posées à Zorro, lot après lot
    assert zorro.asks[:10] == [
        (0, 0, 5),  # 1. ouverture
        (0, 5, 10),
        (0, 10, 15),  # la prise de parole d'Alice l'annule
        (1, 0, 1),  # 2. la locution d'Alice, dès son ouverture
        (1, 1, 4),  # 3. « Bonjour ! »
        (1, 4, 9),  # 4. la suite, reçue pendant la diffusion
        (1, 7, 10),  # 5. la fin, remise après la main levée
        (2, 0, 5),  # 6. le silence
        (3, 0, 1),  # 7. Zorro est interrogé sur sa propre locution, dès son ouverture
        (3, 1, 6),
    ]
    # 2. la prise de parole d'Alice tronque au présent et annule la demande
    # en cours ; 5. la main levée tronque à (1, 6) ; 7. la prise de parole
    # de Zorro tronque le silence ; 8. Benjamin tronque la locution de Zorro
    assert zorro_operations(zorro, Op.TRUNCATE) == [
        (Marker(0, 4),),
        (Marker(1, 7),),
        (Marker(2, 5),),
        (Marker(3, 3),),
    ]
    cancelled = {c.request_id for _, c in pilot.commands if isinstance(c, Cancel)}
    third_ask = next(c for _, c in pilot.commands if isinstance(c, Ask) and c.start == 10)
    assert third_ask.request_id in cancelled
    assert alice.floors == benjamin.floors == 1
    assert [c for _, c in pilot.commands if isinstance(c, Generate)] != []
    # le transcript final
    assert shape(engine.transcript)[:5] == [
        ("silence", 4),
        ("locution", "alice", "Bonjour ! Comment allez-vous ?"),
        ("silence", 5),
        ("locution", "zorro", "Je"),
        ("locution", "benjamin", "Enchanté."),
    ]
    assert len(engine.transcript.event(1).ticks) == 10  # ouverture comprise


def test_the_raised_hand_reaches_humans_after_the_tick_it_closes():
    _, pilot, alice, _, zorro = play()
    # Zorro reçoit la troncature, l'annotation, puis la fin du texte d'Alice
    kinds = [op.kind for op in zorro.received]
    i = kinds.index(Op.ADD_ANNOTATION)
    assert kinds[i - 1 : i + 2] == [Op.TRUNCATE, Op.ADD_ANNOTATION, Op.EXTEND_LOCUTION]
    assert zorro.received[i + 1].data[0] == " allez-vous ?"
    # les humains reçoivent l'annotation juste après le tick « ent »
    pieces = [
        (op.kind, op.data[0]) for op in alice.received if op.kind is not Op.EXTEND_SILENCE
    ]
    j = pieces.index((Op.ADD_ANNOTATION, AnnotationType.HAND_RAISE))
    assert pieces[j - 1] == (Op.EXTEND_LOCUTION, "ent")


def test_zorro_speaks_once_his_segment_is_generated():
    _, pilot, alice, _, zorro = play()
    # Zorro reçoit l'ouverture de sa locution, puis son segment entier
    assert zorro_operations(zorro, Op.ADD_LOCUTION)[1][0] == "zorro"
    text, cuts = zorro_operations(zorro, Op.EXTEND_LOCUTION)[3]
    assert (text, len(cuts)) == (ZORRO_SAYS, 8)  # 8 ticks de texte
    # les humains n'entendent que le début de la locution de Zorro
    heard = [
        (op.kind, op.data[0])
        for _, c in pilot.commands
        if isinstance(c, SendToReactive) and c.participant_id == "alice"
        for op in [c.message.data]
        if c.message.type is EngineMessageType.OPERATION
        and op.kind in (Op.ADD_LOCUTION, Op.EXTEND_LOCUTION)
    ]
    start = heard.index((Op.ADD_LOCUTION, "zorro"))
    assert heard[start + 1 : start + 4] == [
        (Op.EXTEND_LOCUTION, "J"),
        (Op.EXTEND_LOCUTION, "e"),
        (Op.ADD_LOCUTION, "benjamin"),
    ]
