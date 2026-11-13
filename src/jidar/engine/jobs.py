"""Le travail confié à un participant spéculatif — opérations sur sa copie,
demandes `ask` et `generate` —, commun aux pilotes (conception 4.6) : son
exécution synchrone, et le retrait d'une demande annulée de sa file."""

from collections import deque
from collections.abc import Iterable

from jidar.participant.speculative import SpeculativeParticipant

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
