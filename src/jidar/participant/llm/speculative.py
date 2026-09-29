from jidar.transcript.model import Annotation, Event, Marker

from .interruption import Interruption


class SpeculativeParticipantInterface:
    """Squelette du participant LLM (phase 2).

    La réplique du participant LLM est mise à jour par les opérations du
    cœur du transcript (A.24) : le moteur y diffuse le contenu commité et
    spéculatif — append + troncature (A.23). Le moteur pose aussi ses
    questions : `generate` (« que veux-tu dire ? ») et
    `ask` (« veux-tu agir ? ») (A.23).
    """

    # le participant n'a pas besoin de maintenir des marqueurs.
    # C'est l'engine qui en a besoin.

    def add_event(self, event: Event) -> None:
        # ajoute un événement après le dernier (append, A.23)
        ...

    def extend_locution(self, locution: list[str]) -> None:
        # prolonge la dernière locution avec les ticks du chunk (A.17)
        ...

    def add_annotation(self, annotation: Annotation) -> None:
        # ajoute une annotation au dernier événement
        ...

    def delete_after(self, marker: Marker) -> None:
        # tronque : supprime tout ce qui suit le marqueur (truncate, A.23)
        ...

    def generate(self) -> str:
        # génère le début ou la suite de la locution (« que veux-tu dire ? »,
        # A.23), selon ce qui a déjà été généré.
        # Cette fonction est aléatoire.
        # Ne modifie pas l'état du participant.
        # Renvoie une seule chaîne de caractères.
        ...

    def ask(self, event: Event, start: int, end: int) -> list[Interruption]:
        # « veux-tu agir ? » (A.23) : renvoie les actions interruptives de
        # l'événement dans l'intervalle de ticks [start, end[. En général,
        # seule la première compte : le moteur l'intègre dans le transcript
        # et redemande les générations et interruptions à partir de l'action
        # intégrée, en partant de l'hypothèse qu'il n'y a pas
        # d'interruptions sur ce lot de ticks.
        # Cette fonction est aléatoire.
        # Ne modifie pas l'état du participant.
        ...
