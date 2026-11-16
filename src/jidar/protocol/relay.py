"""Le relais d'un participant réactif (conception 3.4) et la file lue par
lots qui en porte chaque sens."""

import threading
from collections import deque

from .reactive import EngineMessage, ParticipantMessage


class BatchQueue[T]:
    """Une file entre fils : des producteurs y déposent des éléments un à un,
    un lecteur les retire tous d'un coup, dans l'ordre de dépôt. C'est le
    canal de chaque sens d'un relais (conception 3.4)."""

    def __init__(self) -> None:
        self._items: deque[T] = deque()
        self._cond = threading.Condition()

    def put(self, item: T) -> None:
        """Dépose un élément et réveille le lecteur en attente."""
        with self._cond:
            self._items.append(item)
            self._cond.notify()

    def wait_not_empty(self, timeout: float | None = None) -> bool:
        """Attend qu'au moins un élément soit disponible, sans le retirer ;
        `False` si le délai expire avant."""
        with self._cond:
            return self._cond.wait_for(lambda: len(self._items) > 0, timeout)

    def get_all(self) -> list[T]:
        """Retire et renvoie tous les éléments disponibles, sans attendre."""
        with self._cond:
            items = list(self._items)
            self._items.clear()
            return items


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
