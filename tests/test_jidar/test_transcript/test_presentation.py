"""Présentation : rendu complet de la réplique (I.1, I.2, conception 2.9, 2.7).

La réplique est totalement rendable (conception 2.7) : les tests construisent la
réplique par les opérations du cœur (le test joue le moteur — le filtrage
par visibilité est un point du moteur, conception 2.7) et rendent la réplique pour
un participant donné, au format texte par défaut (conception 2.9).
"""

import pytest

from jidar.transcript.model import (
    AnnotationType,
    Document,
    EndCause,
    EventType,
    Marker,
    event_prefix,
)
from jidar.transcript.presentation import (
    TextFormat,
    ThoughtNote,
    display_name,
    render_event,
    render_overview,
    render_view,
)
from test_jidar.test_transcript.helpers import (
    add_spoken,
    extension_content,
    make_replica,
)


def scenario_i2_replica():
    """Scénario I.2 de la spec : Charlie parle, Benjamin demande un aparté
    au MJ — la réplique rejoue les opérations du moteur (conception 2.7)."""
    replica = make_replica()
    add_spoken(replica, "charlie", "J'accepte qu'on me bande les yeux")
    replica.add_annotation(
        AnnotationType.ASIDE_REQUEST, "benjamin", frozenset({"benjamin", "alice"})
    )
    replica.extend_locution(
        *extension_content(" mais pas qu'on me lie les mains.", "J'accepte qu'on me bande les yeux")
    )
    return replica


def test_spec_scenario_i2_requester_view():
    replica = scenario_i2_replica()
    expected = (
        "[Charlie parle] J'accepte qu'on me bande les yeux "
        "[Benjamin demande un aparté] "
        "mais pas qu'on me lie les mains."
    )
    assert render_view(replica, "benjamin") == expected


def test_spec_scenario_i2_game_master_view():
    replica = scenario_i2_replica()
    expected = (
        "[Charlie parle] J'accepte qu'on me bande les yeux "
        "[Benjamin demande un aparté] "
        "mais pas qu'on me lie les mains."
    )
    assert render_view(replica, "alice") == expected


def test_spec_scenario_i2_other_participants_view():
    replica = scenario_i2_replica()
    expected = "[Charlie parle] J'accepte qu'on me bande les yeux mais pas qu'on me lie les mains."
    assert render_view(replica, "charlie") == expected
    assert render_view(replica, "denis") == expected


def test_game_master_locution_head():
    replica = make_replica()
    add_spoken(replica, "alice", "Tu arrives enfin.")
    assert render_view(replica, "charlie") == "[MJ Alice parle] Tu arrives enfin."


def test_player_locution_head():
    replica = make_replica()
    add_spoken(replica, "benjamin", "Je reste.")
    assert render_view(replica, "charlie") == "[Benjamin parle] Je reste."


def test_silence_marker():
    replica = make_replica()
    replica.add_silence(41)
    assert render_view(replica, "charlie") == "[Silence 4,1 s]"


def test_silence_marker_grows_with_extension():
    # la réplique est totalement rendable : le silence se rend sur sa durée
    # accumulée, qui croît par `extend_silence` (conception 2.4, 2.7).
    replica = make_replica()
    replica.add_silence(1)
    assert render_view(replica, "charlie") == "[Silence 0,1 s]"
    replica.extend_silence(3)
    assert render_view(replica, "charlie") == "[Silence 0,4 s]"


def test_silence_annotation_marker():
    replica = make_replica()
    replica.add_silence(3)
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "denis", frozenset({"denis", "alice"})
    )  # dernier tick dérivé du silence : 2
    assert render_view(replica, "denis") == "[Silence 0,3 s] [Denis lève la main]"
    assert render_view(replica, "charlie") == "[Silence 0,3 s]"


def test_annotation_splits_the_silence():
    # spec I.5 : le silence écoulé, la balise, puis le silence qui reprend ;
    # une annotation invisible du participant ne coupe pas le silence.
    replica = make_replica()
    replica.add_silence(23)
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "benjamin", replica.all_participant_ids
    )
    replica.extend_silence(10)
    replica.add_annotation(
        AnnotationType.ASIDE_REQUEST, "denis", frozenset({"denis", "alice"})
    )
    replica.extend_silence(5)
    assert render_view(replica, "charlie") == (
        "[Silence 2,3 s] [Benjamin lève la main] [Silence 1,5 s]"
    )
    assert render_view(replica, "denis") == (
        "[Silence 2,3 s] [Benjamin lève la main] [Silence 1,0 s] "
        "[Denis demande un aparté] [Silence 0,5 s]"
    )


def test_hand_raise_annotation():
    # l'action invalide tout ce qui suit : la main est levée au dernier
    # tick de la base, la locution se prolonge après (I.4, conception 2.4).
    replica = make_replica()
    add_spoken(replica, "charlie", "Un")
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "denis", frozenset({"denis", "benjamin", "charlie", "alice"})
    )  # dernier tick dérivé de « Un » : 0
    replica.extend_locution(*extension_content(" long discours.", "Un"))
    assert (
        render_view(replica, "denis")
        == "[Charlie parle] Un [Denis lève la main] long discours."
    )


def test_hand_lower_annotation():
    # I.7, conception 2.6 : la main ne se baisse que levée — le lever précède le
    # baisser, les deux rattachés au même tick.
    replica = make_replica()
    add_spoken(replica, "charlie", "Un")
    all_ids = frozenset({"denis", "benjamin", "charlie", "alice"})
    replica.add_annotation(AnnotationType.HAND_RAISE, "denis", all_ids)
    replica.add_annotation(AnnotationType.HAND_LOWER, "denis", all_ids)
    replica.extend_locution(*extension_content(" long discours.", "Un"))
    assert (
        render_view(replica, "denis")
        == "[Charlie parle] Un [Denis lève la main] [Denis baisse la main] long discours."
    )


def test_aside_events_rendering():
    # spec I.8 : l'aparté est transparent — début, composition et fin sont
    # visibles de tous ; son contenu ne l'est que des membres (la copie de
    # Charlie porte des slots SKIP à sa place).
    alice_replica = make_replica()
    charlie_replica = make_replica()
    members = frozenset({"alice", "benjamin"})
    for replica in (alice_replica, charlie_replica):
        replica.add_event(
            EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]}
        )
    add_spoken(alice_replica, "alice", "Un secret.", visibility=members)
    charlie_replica.skip_event()
    for replica in (alice_replica, charlie_replica):
        replica.add_event(
            EventType.ASIDE_REMOVE_PARTICIPANT, payload={"participant": "benjamin"}
        )
        replica.add_event(EventType.ASIDE_END)
    assert render_view(alice_replica, "alice") == (
        "[Aparté : MJ Alice, Benjamin]\n[MJ Alice parle] Un secret.\n"
        "[Benjamin quitte l'aparté]\n[Fin d'aparté]"
    )
    assert render_view(charlie_replica, "charlie") == (
        "[Aparté : MJ Alice, Benjamin]\n[Benjamin quitte l'aparté]\n[Fin d'aparté]"
    )


def test_absents_discover_hand_changes_just_before_the_end_of_the_aside():
    # spec I.8 : un changement de main pendant l'aparté est signalé à un
    # absent juste avant la fin de l'aparté ; les membres l'ont vu en direct.
    members = frozenset({"alice", "benjamin"})
    alice_replica = make_replica()
    charlie_replica = make_replica()
    for replica in (alice_replica, charlie_replica):
        replica.add_event(
            EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]}
        )
    add_spoken(alice_replica, "alice", "Bien.", visibility=members)
    alice_replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", members)
    charlie_replica.skip_event()
    for replica in (alice_replica, charlie_replica):
        replica.add_event(EventType.ASIDE_END, payload={"hands_raised": ["benjamin"]})
    assert render_view(alice_replica, "alice") == (
        "[Aparté : MJ Alice, Benjamin]\n[MJ Alice parle] Bien. "
        "[Benjamin lève la main]\n[Fin d'aparté]"
    )
    assert render_view(charlie_replica, "charlie") == (
        "[Aparté : MJ Alice, Benjamin]\n[Benjamin lève la main] [Fin d'aparté]"
    )
    # l'état perçu par l'absent rattrape celui du monde
    assert charlie_replica.state.hands_raised == frozenset({"benjamin"})


def test_joiner_discovers_hand_changes_just_before_joining():
    # spec I.8 : un participant ajouté découvre, juste avant son arrivée,
    # les changements de main survenus depuis le début de l'aparté.
    members = frozenset({"alice", "charlie"})
    benjamin_replica = make_replica()
    add_spoken(benjamin_replica, "alice", "Avant.")
    benjamin_replica.add_annotation(
        AnnotationType.HAND_RAISE, "charlie", benjamin_replica.all_participant_ids
    )
    benjamin_replica.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "charlie"]}
    )
    benjamin_replica.skip_event()  # contenu de l'aparté : Charlie baisse la main
    benjamin_replica.add_event(
        EventType.ASIDE_ADD_PARTICIPANT,
        payload={"participant": "benjamin", "hands_raised": []},
    )
    add_spoken(benjamin_replica, "alice", "Bienvenue.", visibility=members | {"benjamin"}
    )
    benjamin_replica.add_event(EventType.ASIDE_END, payload={"hands_raised": []})
    assert render_view(benjamin_replica, "benjamin") == (
        "[MJ Alice parle] Avant. [Charlie lève la main]\n[Aparté : MJ Alice, Charlie]\n"
        "[Charlie baisse la main] [Benjamin rejoint l'aparté]\n"
        "[MJ Alice parle] Bienvenue.\n[Fin d'aparté]"
    )
    assert benjamin_replica.state.hands_raised == frozenset()


def test_missed_hand_changes_are_rendered_in_author_order():
    # spec I.2 : les annotations d'une même frontière s'affichent par ordre
    # d'auteur — les changements de main manqués aussi, levées et baissées
    # mêlées.
    replica = make_replica()
    replica.add_silence(2)
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "benjamin", replica.all_participant_ids
    )
    replica.add_event(
        EventType.ASIDE_START, payload={"participants": ["alice", "benjamin", "charlie"]}
    )
    replica.skip_event()  # pendant l'aparté : Alice et Charlie lèvent, Benjamin baisse
    replica.add_event(EventType.ASIDE_END, payload={"hands_raised": ["alice", "charlie"]})
    assert render_view(replica, "denis").split("\n")[-1] == (
        "[MJ Alice lève la main] [Benjamin baisse la main] [Charlie lève la main] "
        "[Fin d'aparté]"
    )


def test_annotations_of_a_same_frontier_are_rendered_in_author_order():
    # spec I.2 : quel que soit l'ordre dans lequel le moteur les a inscrites.
    everyone = frozenset({"alice", "benjamin", "charlie", "denis"})
    replica = make_replica()
    add_spoken(replica, "alice", "Bien")
    replica.add_annotation(AnnotationType.HAND_RAISE, "denis", everyone)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", everyone)
    replica.extend_locution(*extension_content(" sûr.", "Bien"))
    replica.add_silence(3)
    replica.add_annotation(AnnotationType.HAND_RAISE, "charlie", everyone)
    replica.add_annotation(AnnotationType.HAND_LOWER, "benjamin", everyone)
    assert render_view(replica, "alice") == (
        "[MJ Alice parle] Bien [Benjamin lève la main] [Denis lève la main] sûr.\n"
        "[Silence 0,3 s] [Benjamin baisse la main] [Charlie lève la main]"
    )


def test_aside_request_and_its_cancellation():
    members = frozenset({"alice", "benjamin"})
    replica = make_replica()
    replica.add_silence(2)
    replica.add_annotation(AnnotationType.ASIDE_REQUEST, "benjamin", members)
    replica.extend_silence(4)
    replica.add_annotation(AnnotationType.ASIDE_REQUEST_CANCEL, "benjamin", members)
    assert render_view(replica, "alice") == (
        "[Silence 0,2 s] [Benjamin demande un aparté] "
        "[Silence 0,4 s] [Benjamin annule sa demande d'aparté]"
    )
    assert render_view(replica, "charlie") == "[Silence 0,6 s]"


def test_an_event_is_only_rendered_for_a_participant_who_perceives_it():
    # la copie d'un participant ne porte que ce qui lui est visible : rendre
    # pour lui un événement qu'il ne perçoit pas est une erreur du moteur.
    replica = make_replica()
    add_spoken(replica, "alice", "Un secret.", visibility=frozenset({"alice", "benjamin"})
    )
    with pytest.raises(ValueError):
        render_view(replica, "charlie")
    assert render_event(replica, replica.event(0), "benjamin") == "[MJ Alice parle] Un secret."
    replica.skip_event()
    assert render_event(replica, replica.event(1), "charlie") is None


def test_document_annotations_rendering():
    # octroi et révocation : annotations sur l'événement principal en cours
    # — la réplique porte ses propres documents (copies locales, conception 2.7).
    replica = make_replica()
    replica.add_document(
        Document(id="lettre", content="Cher ami...", metadata={"title": "Lettre du port"})
    )
    add_spoken(replica, "alice", "Voici la lettre")
    all_ids = frozenset({"denis", "benjamin", "charlie", "alice"})
    replica.add_annotation(
        AnnotationType.DOCUMENT_GRANT,
        "alice",
        all_ids,
        payload={"document_id": "lettre", "participants": ["charlie", "denis"]},
    )
    replica.extend_locution(*extension_content(" du port.", "Voici la lettre"))
    replica.add_silence(6)
    replica.add_annotation(
        AnnotationType.DOCUMENT_REVOKE,
        "alice",
        all_ids,
        payload={"document_id": "lettre", "participants": ["denis"]},
    )  # dernier tick dérivé de la durée : 5
    replica.extend_silence(4)
    rendered = render_view(replica, "charlie")
    assert rendered.startswith("[MJ Alice parle]")
    assert '[Le document "Lettre du port" est remis à : Charlie, Denis]' in rendered
    # la révocation coupe le silence à sa frontière (spec I.5)
    assert rendered.endswith(
        '[Silence 0,6 s] [Le document "Lettre du port" est retiré à : Denis] [Silence 0,4 s]'
    )


def test_presentation_is_swappable():
    replica = make_replica()
    replica.add_silence(41)
    custom = TextFormat(silence="[silence {seconds} s]")
    assert render_view(replica, "charlie", custom) == "[silence 4,1 s]"


def test_truncated_locution_renders_truncated_text():
    # la troncature (I.4) tronque la donnée : la réplique rend le texte
    # tronqué, entier (conception 2.7).
    replica = make_replica()
    add_spoken(replica, "charlie", "J'aime les chatons")
    replica.delete_after(Marker(event_index=0, boundary=3))
    assert render_view(replica, "denis") == "[Charlie parle] J'aime"


def test_replica_skip_slot_renders_nothing():
    # conception 2.7 : le slot SKIP ne rend rien — la copie avec le trou rend
    # le même texte que la copie équivalente sans l'événement invisible.
    gapped = make_replica()
    add_spoken(gapped, "charlie", "Bonjour.")
    gapped.skip_event()  # locution secrète non portée : slot SKIP
    add_spoken(gapped, "denis", "Et vous ?")
    dense = make_replica()
    add_spoken(dense, "charlie", "Bonjour.")
    add_spoken(dense, "denis", "Et vous ?")
    assert render_view(gapped, "denis") == render_view(dense, "denis")
    assert render_view(gapped, "denis") == "[Charlie parle] Bonjour.\n[Denis parle] Et vous ?"


def test_display_name_from_replica():
    replica = make_replica()
    assert display_name(replica, "alice") == "MJ Alice"
    assert display_name(replica, "charlie") == "Charlie"


def test_event_prefix_renders_like_a_truncation():
    """Le préfixe d'un événement se rend comme la copie tronquée au même
    marqueur (conception 2.4), sans toucher l'événement d'origine."""
    replica = scenario_i2_replica()
    event = replica.event(0)
    for boundary in range(1, event.duration_ticks + 1):
        truncated = scenario_i2_replica()
        truncated.delete_after(Marker(0, boundary))
        expected = render_view(truncated, "benjamin")
        assert render_event(replica, event_prefix(event, boundary), "benjamin") == expected
    assert render_view(replica, "benjamin") == render_view(scenario_i2_replica(), "benjamin")


def test_event_prefix_of_a_silence_keeps_earlier_annotations():
    replica = make_replica()
    replica.add_silence(5)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", frozenset({"charlie"}))
    replica.extend_silence(10)
    event = replica.event(0)
    # le tick d'ouverture ne dure rien : la frontière b suit b − 1 ticks de silence
    assert render_event(replica, event_prefix(event, 4), "charlie") == "[Silence 0,3 s]"
    assert render_event(replica, event_prefix(event, 9), "charlie") == (
        "[Silence 0,5 s] [Benjamin lève la main] [Silence 0,3 s]"
    )


def test_a_zero_second_silence_renders_nothing_but_its_annotations():
    # spec I.5, conception 2.9
    replica = make_replica()
    add_spoken(replica, "alice", "Bonjour.")
    replica.end_event(EndCause.STOP_SPEAKING, "alice")
    replica.add_silence(0)
    replica.end_event(EndCause.TAKE_FLOOR, "charlie")
    add_spoken(replica, "charlie", "Salut.")
    assert render_view(replica, "denis") == "[MJ Alice parle] Bonjour.\n[Charlie parle] Salut."
    replica.delete_after(Marker(1, 1))
    replica.add_annotation(AnnotationType.HAND_RAISE, "denis", replica.all_participant_ids)
    assert render_view(replica, "denis").split("\n")[1] == "[Denis lève la main]"


def test_a_locution_without_text_ends_with_a_tag():
    # conception 2.9 : [X s'interrompt] quand son locuteur l'a terminée
    replica = make_replica()
    replica.add_locution("charlie")
    replica.end_event(EndCause.STOP_SPEAKING, "charlie")
    assert render_view(replica, "denis") == "[Charlie parle] [Charlie s'interrompt]"
    cut = make_replica()
    cut.add_locution("charlie")
    cut.end_event(EndCause.TAKE_FLOOR, "denis")
    assert render_view(cut, "alice") == "[Charlie parle] [Denis coupe la parole]"


# --- Vue d'ensemble (démos, expériences) -------------------------------------


def test_overview_shows_every_annotation_whatever_its_visibility():
    # un silence : sa durée, puis une ligne par annotation, à son instant.
    replica = make_replica()
    replica.add_silence(23)
    replica.add_annotation(
        AnnotationType.ASIDE_REQUEST, "denis", frozenset({"denis", "alice"})
    )
    replica.extend_silence(5)
    assert render_view(replica, "charlie") == "[Silence 2,8 s]"
    assert render_overview(replica) == "[Silence 2,8 s]\n    [2,3 s : Denis demande un aparté]"


def test_overview_annotations_of_a_silence_are_in_order():
    # dans l'ordre des frontières, et par auteur à une même frontière.
    replica = make_replica()
    replica.add_silence(4)
    everyone = replica.all_participant_ids
    replica.add_annotation(AnnotationType.HAND_RAISE, "denis", everyone)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", everyone)
    replica.extend_silence(10)
    replica.add_annotation(AnnotationType.HAND_LOWER, "denis", everyone)
    assert render_overview(replica) == (
        "[Silence 1,4 s]\n"
        "    [0,4 s : Benjamin lève la main]\n"
        "    [0,4 s : Denis lève la main]\n"
        "    [1,4 s : Denis baisse la main]"
    )


def test_overview_shows_events_whatever_their_visibility():
    # le contenu d'un aparté, invisible des absents, y figure.
    members = frozenset({"alice", "benjamin"})
    replica = make_replica()
    replica.add_event(EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]})
    add_spoken(replica, "alice", "Un secret.", visibility=members)
    replica.add_annotation(AnnotationType.HAND_RAISE, "benjamin", members)
    replica.add_event(EventType.ASIDE_END, payload={"hands_raised": ["benjamin"]})
    assert render_overview(replica) == (
        "[Aparté : MJ Alice, Benjamin]\n[MJ Alice parle] Un secret. "
        "[Benjamin lève la main]\n[Fin d'aparté]"
    )


def test_overview_renders_no_skip_slot_and_no_missed_hand_change():
    # les changements de main manqués sont propres à la vue d'un absent.
    replica = make_replica()
    replica.add_event(EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]})
    replica.skip_event()
    replica.add_event(EventType.ASIDE_END, payload={"hands_raised": ["benjamin"]})
    assert render_view(replica, "charlie").endswith("[Benjamin lève la main] [Fin d'aparté]")
    assert render_overview(replica) == "[Aparté : MJ Alice, Benjamin]\n[Fin d'aparté]"
    # les pensées d'un slot SKIP restent à leur place
    thoughts = {1: [ThoughtNote("denis", 1, 3, "Hum.")]}
    assert render_overview(replica, thoughts=thoughts) == (
        "[Aparté : MJ Alice, Benjamin]\n    [0,0 s -> 0,2 s : Denis pense] Hum.\n"
        "[Fin d'aparté]"
    )


def test_overview_thoughts_follow_the_annotations_by_author_then_start():
    # par auteur dans l'ordre de la table (MJ Alice, Benjamin, Charlie,
    # Denis), puis par début.
    replica = make_replica()
    replica.add_silence(20)
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "benjamin", replica.all_participant_ids
    )
    replica.extend_silence(10)
    thoughts = {0: [
        ThoughtNote("denis", 15, 25, "Oui."),
        ThoughtNote("charlie", 21, 31, "Fin…"),
        ThoughtNote("charlie", 2, 12, "Bon."),
    ]}
    assert render_overview(replica, thoughts=thoughts) == (
        "[Silence 3,0 s]\n"
        "    [2,0 s : Benjamin lève la main]\n"
        "    [0,1 s -> 1,1 s : Charlie pense] Bon.\n"
        "    [2,0 s -> 3,0 s : Charlie pense] Fin…\n"
        "    [1,4 s -> 2,4 s : Denis pense] Oui."
    )


def test_overview_silence_of_zero_seconds():
    # rien sans annotation ni pensée ; sinon sa durée, puis ses lignes.
    replica = make_replica()
    replica.add_silence(0)
    assert render_overview(replica) == ""
    replica.add_annotation(
        AnnotationType.HAND_RAISE, "benjamin", replica.all_participant_ids
    )
    assert render_overview(replica) == "[Silence 0,0 s]\n    [0,0 s : Benjamin lève la main]"


def test_overview_thoughts_follow_other_events_and_trail_after_the_last_one():
    replica = make_replica()
    add_spoken(replica, "charlie", "Je reste.")
    thoughts = {0: [ThoughtNote("denis", 1, 2, "(a)")], 5: [ThoughtNote("denis", 1, 2, "(b)")],
                3: [ThoughtNote("benjamin", 1, 2, "(c)")]}
    assert render_overview(replica, thoughts=thoughts) == (
        "[Charlie parle] Je reste.\n"
        "    [0,0 s -> 0,1 s : Denis pense] (a)\n"
        "    [0,0 s -> 0,1 s : Benjamin pense] (c)\n"
        "    [0,0 s -> 0,1 s : Denis pense] (b)"
    )
