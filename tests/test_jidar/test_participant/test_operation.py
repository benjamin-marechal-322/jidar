"""Les opérations de copie appliquées au cœur d'une copie (conception 3.2)."""

from jidar.participant.operation import ReplicaOperation, ReplicaOperationKind, apply_to_core
from jidar.transcript import AnnotationType, EndCause, EventEnd
from test_jidar.test_transcript.helpers import locution_content, make_replica


def test_a_replica_receives_the_end():
    replica = make_replica()
    replica.add_locution("charlie", *locution_content("Bonjour."))
    end = ReplicaOperation(ReplicaOperationKind.END_EVENT, (EndCause.TAKE_FLOOR, "denis"))
    apply_to_core(replica, end)
    assert replica.event(0).end == EventEnd(EndCause.TAKE_FLOOR, "denis")


def test_a_replica_removes_an_annotation_it_carries():
    replica = make_replica()
    everyone = frozenset({"alice", "benjamin", "charlie", "denis"})
    replica.add_silence(2, visibility=everyone)
    replica.add_annotation(AnnotationType.HAND_RAISE, "charlie", everyone)
    remove = ReplicaOperation(
        ReplicaOperationKind.REMOVE_ANNOTATION, (AnnotationType.HAND_RAISE, "charlie")
    )
    apply_to_core(replica, remove)
    assert replica.event(0).annotations == {}
    assert replica.state.hands_raised == frozenset()
