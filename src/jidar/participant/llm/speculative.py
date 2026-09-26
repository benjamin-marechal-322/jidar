from .interruption import Interruption


class SpeculativeParticipantInterface:

    # génération de la locution en ne supposant aucune interruption
    # interruption de la locution en cours : est-ce que tu interromps la locution entre tel et
    # tel ticks, si oui, à quel moment ?
    # gestion de la position des marqueurs :
    # un marqueur est la donnée d'un numéro d'évènement et d'un nombre de ticks
    # 3 marqueurs :
    # - le marqueur indiquant le présent, tout ce qui précède appartient au passé et n'est pas
    #   censé être modifié
    # - le marqueur indiquant le présent dans la simulation de la suite
    # - le marqueur indiquant la fin de ce qui a été généré (locution), sous l'hypothèse d'aucune
    #   interruption.

    # le participant n'a pas besoin de maintenir des marqueurs.
    # C'est l'engine qui en a besoin.

    def append_event(self, event) -> None:
        # ajoute un évènement après le dernier
        ...

    def extend_locution(self, locution: list[str]) -> None:
        # ajoute la locution (formatée en liste de ticks) au dernier évènement
        ...

    def add_annotation(self, annotation) -> None:
        # ajoute une annotation au dernier évènement
        ...

    def delete_after(self, end):
        # supprime tout ce qui suit le marqueur end (évènements principaux, locutions, annotations)
        ...

    def generate_locution(self) -> str:
        # génère le début ou la suite de la locution, selon ce qui a déjà été généré.
        # Cette fonction est aléatoire.
        # Ne modifie pas l'état du participant
        # Renvoie une seule chaine de caractère
        ...

    def generate_interruptions(self, start, end) -> list[Interruption]:
        # Renvoie les actions interruptives entre les marqueurs start et end.
        # En général, seule la première compte, car le moteur l'intègrera dans le transcript
        # et redemandera les générations et interruptions à partir de l'action intégrée.
        # en partant de l'hypothèse qu'il n'y a pas d'interruptions sur ce lot de ticks.
        # Cette fonction est aléatoire.
        # Ne modifie pas l'état du participant
        ...
