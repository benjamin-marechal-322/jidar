from .model import (
    REVEAL_EVENT_AND_PARTICIPANTS,
    REVEAL_EVENT_ONLY,
    REVEAL_NONE,
    Event,
    EventType,
    Marker,
    Participant,
    Transcript,
)


class ParticipantView:
    """Le transcript local d'un participant : préfixe dense du transcript
    partagé, avec son présent propre (A.21).

    La vue stocke un slot par événement du transcript — la position est
    l'index du transcript : l'événement s'il est visible par le participant,
    l'événement d'un `aside_end` invisible à révélation non nulle (le
    `payload` porte la révélation, I.8), sinon `None`. Aucune donnée d'un
    événement invisible n'est stockée. Le marqueur du présent et tous les
    index (troncature, lecture) sont exprimés dans l'espace du transcript :
    le marqueur du moteur (III.2) s'applique à la vue tel quel, sans
    conversion.

    La vue grandit par ajout en fin (contrainte KV cache, spec III.6) ; la
    seule exception est la troncature, qui modélise une coupure au marqueur
    (locution ou silence, spec I.4). Le présent de la vue ne recule jamais,
    sauf par `truncate_to`.

    Le moteur passe l'information, la vue la stocke : `apply_event` reçoit
    l'événement comme paramètre. Phase 1 : les tests et la démo jouent le
    rôle du hôte du participant, avec des références partagées — la
    présentation lit les annotations vivement sur l'événement, filtrées par
    la visibilité du participant au moment du rendu (A.4, A.17). Phase 2 :
    le hôte du participant instancie la vue et applique les messages
    `VIEW_UPDATE` du moteur avec des copies locales (A.21).
    """

    def __init__(self, transcript: Transcript, participant_id: str):
        self._transcript = transcript
        self._participant_id = participant_id
        self._participant = transcript.participant(participant_id)
        self._events: list[Event | None] = []
        self._marker = Marker(event_index=-1, tick=0)

    @property
    def transcript(self) -> Transcript:
        return self._transcript

    @property
    def participant(self) -> Participant:
        return self._participant

    @property
    def events(self) -> list[Event | None]:
        return list(self._events)

    def marker(self) -> Marker:
        return self._marker

    def is_visible(self, visibility: frozenset[str]) -> bool:
        return self._participant_id in visibility

    def apply_event(self, event_index: int, event: Event) -> bool:
        """Projette un événement du transcript dans la vue.

        Le moteur passe l'événement, la vue le stocke (A.21). L'index doit
        suivre le préfixe contigu de la vue — la position est l'index du
        transcript (A.21). Le présent de la vue démarre au tick 0 du
        projeté (fail-closed, A.17) : la présentation ne rend que les ticks
        diffusés. Le présent traverse les slots vides sans les rendre — un
        absent d'un aparté ne perçoit rien en temps réel (spec I.8) : seul
        l'événement de fin d'aparté peut lui porter un marqueur de
        révélation. Renvoie True si le slot est porté.
        """
        if event_index != len(self._events):
            raise ValueError("la vue est un préfixe contigu du transcript")
        # Le présent traverse tout slot, porté ou non : il est à l'index du
        # transcript de l'événement appliqué, même invisible (I.8).
        self._marker = Marker(event_index, 0)
        if self.is_visible(event.visibility):
            self._events.append(event)
            return True
        if event.type is EventType.ASIDE_END:
            level = event.payload.get("reveal_level", REVEAL_NONE)
            if level in (REVEAL_EVENT_ONLY, REVEAL_EVENT_AND_PARTICIPANTS):
                self._events.append(event)
                return True
        self._events.append(None)
        return False

    def extend_locution(self, up_to_tick: int) -> None:
        """Avance le présent de la vue dans la dernière locution projetée
        (diffusion tick par tick, III.1, A.17).

        Monotone : le présent de la vue ne recule pas — la seule exception
        est la troncature au marqueur (`truncate_to`, coupure — locution ou
        silence — I.4).
        """
        if not self._events:
            raise ValueError("la vue n'a pas encore projeté d'événement")
        event = self._events[-1]
        if event is None or event.type is not EventType.LOCUTION:
            raise ValueError("le dernier événement projeté n'est pas une locution")
        if not 0 <= up_to_tick <= event.duration_ticks:
            raise ValueError("nombre de ticks hors de la locution")
        if up_to_tick < self._marker.tick:
            raise ValueError("le présent de la vue ne recule pas (sauf troncature)")
        self._marker = Marker(len(self._events) - 1, up_to_tick)

    def advance_silence(self, up_to_tick: int) -> None:
        """Avance le présent de la vue dans le dernier silence projeté
        (A.13, A.17).

        Monotone : le présent de la vue ne recule pas — la seule exception
        est la troncature au marqueur (`truncate_to`, coupure — locution ou
        silence — I.4).
        """
        if not self._events:
            raise ValueError("la vue n'a pas encore projeté d'événement")
        event = self._events[-1]
        if event is None or event.type is not EventType.SILENCE:
            raise ValueError("le dernier événement projeté n'est pas un silence")
        if up_to_tick < 0:
            raise ValueError("nombre de ticks négatif")
        if up_to_tick > event.duration_ticks:
            raise ValueError("le silence est déjà terminé")
        if up_to_tick < self._marker.tick:
            raise ValueError("le présent de la vue ne recule pas (sauf troncature)")
        self._marker = Marker(len(self._events) - 1, up_to_tick)

    def truncate_to(self, marker: Marker) -> None:
        """Coupure : le marqueur du moteur (espace du transcript) s'applique
        tel quel, sans conversion (A.21). Le texte et les annotations de
        l'événement sont déjà tronqués par `delete_after` du transcript
        (A.17) ; la présentation ne rend que les ticks diffusés. Seule
        opération autorisée à reculer le présent de la vue (I.4).

        Le marqueur pointe sur le dernier slot de la vue (la coupure est à
        la tête de la vue) : au-delà du préfixe de la vue, la troncature est
        un no-op (la vue est entièrement avant la coupure) ; en deçà, elle
        est refusée (la vue porterait du contenu au-delà de la coupure),
        comme sur une vue vide (A.17) ; si le dernier slot est vide
        (événement invisible), elle est refusée explicitement — la vue n'a
        aucun contenu de l'événement coupé. Le moteur ne tronque que les
        vues qui voient l'événement coupé (A.17 §4).
        """
        index, tick = marker.event_index, marker.tick
        if index < 0 or tick < 0:
            raise ValueError("marqueur hors de la vue")
        if not self._events:
            raise ValueError("marqueur hors de la vue")
        if index >= len(self._events):
            return
        if index < len(self._events) - 1:
            raise ValueError("la vue porte du contenu au-delà de la coupure")
        event = self._events[index]
        if event is None:
            raise ValueError("l'événement coupé n'est pas projeté dans la vue")
        if tick > event.duration_ticks:
            raise ValueError("nombre de ticks hors de l'événement")
        self._marker = Marker(index, tick)

    def locution_text_up_to(self, event_index: int) -> str:
        """Texte de la locution projetée au présent, par l'index du
        transcript (A.21) : l'événement qui porte le présent rend son texte
        jusqu'au tick du marqueur, les autres leur texte entier — le texte
        d'un événement coupé est déjà tronqué par `delete_after` du
        transcript (A.17). Une locution à 0 tick diffusé ne rend rien
        (fail-closed, A.17)."""
        event = self._events[event_index]
        if event is None or event.type is not EventType.LOCUTION:
            raise ValueError("l'événement n'est pas une locution projetée")
        ticks_count = (
            self._marker.tick
            if event_index == self._marker.event_index
            else event.duration_ticks
        )
        if ticks_count == 0:
            return ""
        if ticks_count >= event.duration_ticks:
            return event.text
        return event.text[: event.cuts[ticks_count - 1]]

    def silence_elapsed_ticks(self, event_index: int) -> int:
        """Ticks écoulés d'un silence, par l'index du transcript (A.21) :
        le présent (marqueur) tant que le silence porte le présent de la
        vue, la durée finale une fois le présent passé (A.13/A.15). La
        spéculation non projetée du transcript ne fait pas basculer la
        durée."""
        event = self._events[event_index]
        if event is None or event.type is not EventType.SILENCE:
            raise ValueError("l'événement n'est pas un silence projeté")
        if event_index == self._marker.event_index:
            return self._marker.tick
        return event.duration_ticks
