"""Ce qui est commun aux pilotes (conception 4.6) : le travail confié à un
participant spéculatif — opérations sur sa copie, demandes `ask` et
`generate` —, son exécution synchrone et le retrait d'une demande annulée de
sa file ; le contrôle des participants donnés à un pilote."""

from collections import deque
from collections.abc import Iterable, Mapping

from jidar.protocol import SpeculativeParticipant

from .engine import Engine
from .signals import ApplyToSpeculative, Ask, AskAnswered, Generate, Input, SegmentGenerated

#: Un ordre destiné à un participant spéculatif, traité dans sa file.
SpeculativeJob = ApplyToSpeculative | Ask | Generate


def run_job(participant: SpeculativeParticipant, job: SpeculativeJob) -> Input | None:
    """Exécute l'ordre ; renvoie la réponse à rapporter au moteur, rien pour
    une opération."""
    match job:
        case ApplyToSpeculative(_, operation):
            participant.apply(operation)
            return None
        case Ask(request_id, _, event_index, start, end):
            actions = participant.ask(event_index, start, end, request_id=request_id)
            return AskAnswered(request_id, tuple(actions))
        case Generate(request_id):
            return SegmentGenerated(request_id, participant.generate(request_id=request_id))


def without_request(jobs: Iterable[SpeculativeJob], request_id: int) -> deque[SpeculativeJob]:
    """La file sans la demande n° `request_id` : une demande annulée qui n'a
    pas commencé en est retirée."""
    return deque(
        job
        for job in jobs
        if not (isinstance(job, (Ask, Generate)) and job.request_id == request_id)
    )


def check_participants(
    engine: Engine, reactive: Mapping[str, object], speculative: Mapping[str, object]
) -> None:
    """Les participants d'un pilote sont exactement ceux du moteur : un écart
    se signale à la construction, pas en cours de partie."""
    for kind, given, expected in (
        ("réactifs", set(reactive), set(engine.reactive_ids)),
        ("spéculatifs", set(speculative), set(engine.speculative_ids)),
    ):
        if given != expected:
            missing, extra = sorted(expected - given), sorted(given - expected)
            raise ValueError(
                f"participants {kind} du pilote différents de ceux du moteur : "
                f"manquants {missing}, en trop {extra}"
            )
