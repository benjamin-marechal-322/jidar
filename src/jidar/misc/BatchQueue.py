# généré par ClaudeAI
from collections import deque
import threading


class BatchQueue:
    def __init__(self):
        self._items = deque()
        self._cond = threading.Condition()

    def put(self, item):
        with self._cond:
            self._items.append(item)
            self._cond.notify()

    def wait_not_empty(self, timeout=None):
        """Attend qu'au moins un élément soit disponible."""
        with self._cond:
            return self._cond.wait_for(lambda: len(self._items) > 0, timeout)

    def get_all(self):
        """Retire et renvoie tous les éléments disponibles."""
        with self._cond:
            items = list(self._items)
            self._items.clear()
            return items

    def get_all_wait(self, timeout=None):
        """Attend jusqu'à ce qu'un élément soit disponible, puis récupère tout.
        Renvoie une liste vide si le timeout expire."""
        with self._cond:
            if not self._cond.wait_for(lambda: self._items, timeout):
                return []

            items = list(self._items)
            self._items.clear()
            return items
