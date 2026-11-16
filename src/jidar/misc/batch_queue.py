"""File d'attente lue par lots, entre deux fils."""

import threading
from collections import deque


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
