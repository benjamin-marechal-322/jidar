from jidar.misc.batch_queue import BatchQueue

from .engine_message import EngineMessage
from .participant_message import ParticipantMessage


class ReactiveParticipantRelay:

    # Cette classe implémente deux queues, l'une pour que le moteur envoie des messages au
    # participant, l'autre pour que le participant envoie des messages au moteur.
    # On pourrait scinder ça en plusieurs canaux et interfaces, mais on va au plus rapide à
    # implémenter, le danger de mal utiliser la classe est faible.

    # Le participant humain voit le flux de la conversation.
    # Excepté si un aparté est en cours, il peut à tout moment interrompre la conversation.
    # Le moteur n'attend pas l'IHM, les délais entre les entrées de l'humain et la réception par
    # le moteur sont au détriment de l'humain.

    def __init__(self):
        self._engine_message_queue = BatchQueue()
        self._participant_message_queue = BatchQueue()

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
