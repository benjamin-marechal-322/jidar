"""Les opérations de copie (conception 3.2) : `apply_to_core` rejoue sur le
cœur d'une copie l'opération que le moteur a faite sur son transcript."""

import pytest

from jidar.protocol import ReplicaOperation, ReplicaOperationKind, apply_to_core
from jidar.transcript import AnnotationType, Document, EndCause, EventType, Marker
from test_jidar.test_transcript.helpers import extension_content, locution_content, make_replica

Kind = ReplicaOperationKind
EVERYONE = frozenset({"alice", "benjamin", "charlie", "denis"})
TEXT, CUTS = locution_content("J'aime les chatons")
PART, PART_CUTS = extension_content(" et les chiens", TEXT)
LETTER = Document(id="lettre", content="Cher ami...")


def nothing(core):
    pass


def opened(core):
    core.add_locution("charlie", visibility=EVERYONE)


def locution(core):
    opened(core)
    core.extend_locution(TEXT, CUTS)


def silence(core):
    core.add_silence(3, visibility=EVERYONE)


def raised_hand(core):
    silence(core)
    core.add_annotation(AnnotationType.HAND_RAISE, "charlie", EVERYONE)


def ended(core):
    locution(core)
    core.end_event(EndCause.STOP_SPEAKING, "charlie")


def locution_then_silence(core):
    locution(core)
    silence(core)


#: Pour chaque espèce d'opération : ce que la copie porte déjà, les données de
#: l'opération, et l'appel direct du cœur auquel elle doit équivaloir.
CASES = {
    Kind.ADD_EVENT: (
        nothing,
        (EventType.ASIDE_START, EVERYONE, {"participants": ["alice", "benjamin"]}),
        lambda core: core.add_event(
            EventType.ASIDE_START,
            visibility=EVERYONE,
            payload={"participants": ["alice", "benjamin"]},
        ),
    ),
    Kind.ADD_LOCUTION: (nothing, ("charlie", EVERYONE), opened),
    Kind.ADD_SILENCE: (nothing, (3, EVERYONE), silence),
    Kind.EXTEND_LOCUTION: (
        locution,
        (PART, PART_CUTS),
        lambda core: core.extend_locution(PART, PART_CUTS),
    ),
    Kind.EXTEND_SILENCE: (silence, (2,), lambda core: core.extend_silence(2)),
    Kind.ADD_ANNOTATION: (
        silence,
        (AnnotationType.HAND_RAISE, "charlie", EVERYONE, None, {}),
        lambda core: core.add_annotation(AnnotationType.HAND_RAISE, "charlie", EVERYONE),
    ),
    Kind.REMOVE_ANNOTATION: (
        raised_hand,
        (AnnotationType.HAND_RAISE, "charlie"),
        lambda core: core.remove_annotation(AnnotationType.HAND_RAISE, "charlie"),
    ),
    Kind.END_EVENT: (
        locution,
        (EndCause.TAKE_FLOOR, "denis"),
        lambda core: core.end_event(EndCause.TAKE_FLOOR, "denis"),
    ),
    Kind.ADD_DOCUMENT: (nothing, (LETTER,), lambda core: core.add_document(LETTER)),
    Kind.SKIP_EVENT: (locution, (), lambda core: core.skip_event()),
    Kind.TRUNCATE: (
        locution_then_silence,
        (Marker(0, 2),),
        lambda core: core.delete_after(Marker(0, 2)),
    ),
    Kind.REMOVE_END: (ended, (), lambda core: core.remove_end()),
}


def test_every_operation_kind_has_a_case():
    assert set(CASES) == set(ReplicaOperationKind)


@pytest.mark.parametrize("kind", list(CASES), ids=lambda kind: kind.value)
def test_an_operation_is_the_same_as_the_direct_call(kind):
    prepare, data, direct = CASES[kind]
    replica, reference = make_replica(), make_replica()
    prepare(replica)
    prepare(reference)
    apply_to_core(replica, ReplicaOperation(kind, data))
    direct(reference)
    assert replica.events == reference.events
    assert replica.state == reference.state
    assert replica.documents == reference.documents
    # l'opération a bien changé quelque chose
    untouched = make_replica()
    prepare(untouched)
    assert (replica.events, replica.state, replica.documents) != (
        untouched.events,
        untouched.state,
        untouched.documents,
    )


def test_replicas_do_not_share_the_data_of_an_operation():
    # conception 2.7 : une copie est autonome, elle ne change que par les
    # opérations qu'elle reçoit — elle garde donc ses propres données, pas
    # celles de l'opération, que les autres copies ont reçue aussi.
    members = ["alice", "benjamin"]
    recipients = ["charlie"]
    letter = Document(id="lettre", content="Cher ami...")
    operations = [
        ReplicaOperation(Kind.ADD_DOCUMENT, (letter,)),
        ReplicaOperation(Kind.ADD_SILENCE, (1, EVERYONE)),
        ReplicaOperation(
            Kind.ADD_ANNOTATION,
            (
                AnnotationType.DOCUMENT_GRANT,
                "alice",
                EVERYONE,
                None,
                {"document_id": "lettre", "participants": recipients},
            ),
        ),
        ReplicaOperation(
            Kind.ADD_EVENT, (EventType.ASIDE_START, EVERYONE, {"participants": members})
        ),
    ]
    first, second = make_replica(), make_replica()
    for operation in operations:
        apply_to_core(first, operation)
        apply_to_core(second, operation)
    # l'émetteur, puis la première copie, modifient ce qu'ils tiennent
    members.append("charlie")
    recipients.append("denis")
    letter.content = "Version du moteur"
    first.event(1).payload["participants"].append("denis")
    first.event(0).annotations[1][0].payload["participants"].clear()
    first.document("lettre").content = "Version de la première copie"
    # la seconde n'a rien vu
    assert second.event(1).payload["participants"] == ["alice", "benjamin"]
    assert second.event(0).annotations[1][0].payload["participants"] == ["charlie"]
    assert second.document("lettre").content == "Cher ami..."


def test_removing_an_annotation_the_replica_does_not_carry_changes_nothing():
    # le moteur ne transmet un retrait qu'aux copies qui voient l'annotation ;
    # une copie qui ne la porte pas reste telle quelle, sans erreur.
    replica = make_replica()
    silence(replica)
    apply_to_core(
        replica, ReplicaOperation(Kind.REMOVE_ANNOTATION, (AnnotationType.HAND_RAISE, "charlie"))
    )
    assert replica.event(0).annotations == {}


@pytest.mark.parametrize(
    "operation",
    [
        ReplicaOperation(Kind.ADD_SILENCE, (3,)),
        ReplicaOperation(Kind.SKIP_EVENT, ("de trop",)),
        ReplicaOperation(Kind.TRUNCATE),
    ],
)
def test_a_malformed_operation_is_rejected(operation):
    replica = make_replica()
    with pytest.raises(ValueError, match="mal formée"):
        apply_to_core(replica, operation)
    assert len(replica) == 0
