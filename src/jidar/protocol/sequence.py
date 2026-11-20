"""La remise en ordre des messages numérotés de la voie réactive
(conception 3.4) : chaque côté les traite dans l'ordre de leurs numéros,
met de côté ceux qui arrivent en avance, et reconnaît un numéro déjà
traité."""


def is_valid_seq(seq: object) -> bool:
    """Un numéro de message valable : un entier, à partir de 1."""
    return isinstance(seq, int) and not isinstance(seq, bool) and seq >= 1


class InOrder[T]:
    """Les messages d'un sens d'un relais, remis dans l'ordre de leurs
    numéros : 1, 2, 3… sans trou."""

    def __init__(self) -> None:
        self._next = 1
        self._early: dict[int, T] = {}

    def push(self, seq: int, item: T) -> list[T] | None:
        """Reçoit le message n° `seq` ; renvoie ceux qui sont désormais prêts,
        dans l'ordre — aucun s'il arrive en avance —, ou `None` si ce numéro
        est déjà traité. Un doublon d'un message mis de côté est ignoré."""
        if not is_valid_seq(seq):
            raise ValueError(f"numéro de message invalide : {seq!r}")
        if seq < self._next:
            return None
        self._early.setdefault(seq, item)
        ready = []
        while self._next in self._early:
            ready.append(self._early.pop(self._next))
            self._next += 1
        return ready
