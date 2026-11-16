from jidar.misc.batch_queue import BatchQueue

from .engine_message import EngineMessage
from .participant_message import ParticipantMessage


class ReactiveParticipantRelay:
    """Le relais d'un participant réactif (conception 3.4) : son seul canal
    avec le moteur, deux files, une par sens. Le moteur y dépose ses
    messages (`put_engine_message`) et y lit ceux du participant
    (`get_participant_messages`) ; le participant, réel ou scripté, fait
    l'inverse.

    Le moteur n'attend jamais le participant : le délai entre le geste d'un
    humain et sa réception par le moteur est au détriment de l'humain.
    """

    def __init__(self) -> None:
        self._engine_message_queue: BatchQueue[EngineMessage] = BatchQueue()
        self._participant_message_queue: BatchQueue[ParticipantMessage] = BatchQueue()

    def put_engine_message(self, engine_message: EngineMessage) -> None:
        self._engine_message_queue.put(engine_message)

    def wait_engine_message(self, timeout: float | None = None) -> bool:
        """Attend un message du moteur ; `False` si le délai expire avant."""
        return self._engine_message_queue.wait_not_empty(timeout)

    def get_engine_messages(self) -> list[EngineMessage]:
        return self._engine_message_queue.get_all()

    def put_participant_message(self, participant_message: ParticipantMessage) -> None:
        self._participant_message_queue.put(participant_message)

    def wait_participant_message(self, timeout: float | None = None) -> bool:
        """Attend un message du participant ; `False` si le délai expire
        avant."""
        return self._participant_message_queue.wait_not_empty(timeout)

    def get_participant_messages(self) -> list[ParticipantMessage]:
        return self._participant_message_queue.get_all()
