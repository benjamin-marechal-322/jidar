"""Démo du module transcript (phase 1).

Une table de jeu : Alice (MJ) et Benjamin, Charlie, David (joueurs).
Chaque section illustre un mécanisme du transcript, avec sa référence dans
la spec (doc/spec/Spécification v0.12.md) et les amendements
(doc/spec/Amendements.md). L'exécution est déterministe : pas de LLM, pas de
réseau.

Exécution : uv run python demos/demo_transcript.py
"""

import sys
from collections.abc import Callable, Sequence

from jidar.transcript import (
    SILENCE_TICK_DURATION,
    AnnotationType,
    EventType,
    FakeNumberConverter,
    Marker,
    Participant,
    ParticipantRole,
    ParticipantView,
    Transcript,
    UniformPacing,
    elapsed_seconds,
    render_view,
    silence_ticks,
)

# Le terminal Windows peut être en page de code locale (cp1252) : on force
# UTF-8 pour l'affichage des accents et guillemets typographiques.
sys.stdout.reconfigure(encoding="utf-8")


def section(num: int, titre: str) -> None:
    print()
    print("=" * 74)
    print(f"Section {num} — {titre}")
    print("=" * 74)


def afficher(transcript: Transcript, titre: str) -> None:
    """Affiche compactement l'état du transcript (événements + présent)."""
    print(f"  {titre} :")
    for i, event in enumerate(transcript.events):
        if event.type is EventType.LOCUTION:
            desc = f"locution {event.speaker} : « {event.text} » ({len(event.ticks)} ticks)"
        elif event.type is EventType.SILENCE:
            desc = f"silence ({event.duration_ticks} ticks)"
        else:
            desc = f"{event.type.value} ({transcript.event_tick_count(event)} tick)"
        if transcript.present.event_index == i:
            desc += "  <- présent"
        print(f"  [{i}] {desc}")
    present = transcript.present
    absolu = (
        0
        if present.event_index == -1
        else transcript.absolute_tick(present.event_index) + present.tick
    )
    print(f"  présent : ({present.event_index}, {present.tick}) — tick absolu {absolu}")


def rejet(label: str, action: Callable[[], None]) -> None:
    """Déclenche une opération censée être refusée par le modèle et affiche
    le rejet. Les invariants du transcript sont des ValueError."""
    try:
        action()
    except ValueError as erreur:
        print(f"  [rejeté] {label}")
        print(f"      -> {erreur}")
        return
    raise AssertionError(f"invariant non respecté : {label}")


def main() -> None:
    section(1, "Mise en place : participants et transcript (I.2)")
    participants = [
        Participant(id="alice", name="Alice", role=ParticipantRole.GAME_MASTER),
        Participant(id="benjamin", name="Benjamin", role=ParticipantRole.PLAYER),
        Participant(id="charlie", name="Charlie", role=ParticipantRole.PLAYER),
        Participant(id="david", name="David", role=ParticipantRole.PLAYER),
    ]
    # Le transcript exige exactement un MJ et des identifiants uniques.
    sans_mj = [p for p in participants if p.id != "alice"]
    deux_mj = [
        participants[0],
        Participant(id="erika", name="Érika", role=ParticipantRole.GAME_MASTER),
        *participants[1:],
    ]
    rejet("aucun MJ", lambda: Transcript(sans_mj))
    rejet("deux MJ", lambda: Transcript(deux_mj))
    rejet(
        "identifiants en double",
        lambda: Transcript([participants[0], participants[1], participants[1]]),
    )
    # Le convertisseur de nombres est pluggable (I.3) ; l'implémentation
    # factice lit les chiffres un à un — l'implémentation LLM contextuelle
    # sera branchée en phase 4.
    transcript = Transcript(participants, number_converter=FakeNumberConverter())
    print(f"participants : {', '.join(p.name for p in transcript.participants.values())}")
    print(f"MJ : {transcript.game_master().name}")
    afficher(transcript, "transcript initial")

    section(2, "Locution : normalisation, points de coupure, ticks (I.2, A.1)")
    event = transcript.add_locution("charlie", "  J'aime les chatons  ")
    # Normalisation (A.4) : espaces multiples supprimés ; le texte est coupé
    # en ticks selon la famille complète — un tick par son voyelle atteint.
    print(f"texte normalisé : « {event.text} »")
    print(f"ticks : {event.ticks}")
    print(f"points de coupure : {event.cuts}")
    print(f"durée intrinsèque : {len(event.ticks)} ticks (dérivée, jamais stockée — A.11)")
    # Un nombre est converti avant le découpage (I.3) : c'est le texte parlé
    # (celui du convertisseur) qui est coupé.
    code = transcript.add_locution("david", "Le code est 1234")
    print(f"« Le code est 1234 » -> « {code.text} » -> {code.ticks}")
    # Le tick absolu est une quantité dérivée (somme des durées précédentes)
    # — il n'est jamais stocké (A.11).
    print(f"tick absolu de l'événement 1 : {transcript.absolute_tick(1)}")
    afficher(transcript, "après les deux locutions")

    section(3, "Production incrémentale des locutions (A.12, A.17)")
    # Le moteur diffuse une locution produite en chunks : l'événement existe
    # avant d'être complet et se prolonge par extend_locution. Contrat de
    # frontière de mot (A.17) : un chunk commence par un espace — le moteur
    # tamponne le mot incomplet avant de l'émettre (phase 2).
    loc = transcript.add_locution("charlie", "Il va")
    ticks_premier_chunk = loc.ticks
    transcript.extend_locution(" partir")
    print(f"après extension : « {loc.text} » -> {loc.ticks}")
    stables = loc.ticks[: len(ticks_premier_chunk)] == ticks_premier_chunk
    print(f"coupures stables des mots terminés : {stables} (A.12)")
    # Rien n'est re-normalisé : le chunk seul est normalisé, le convertisseur
    # de nombres reçoit le texte précédent comme contexte.
    numero = transcript.add_locution("benjamin", "J'ai")
    transcript.extend_locution(" 1234")
    print(f"après extension : « {numero.text} » (numéro entier dans le chunk)")
    # Un chunk sans espace de tête n'est pas une extension : le mot est coupé
    # à mi-mot — c'est la fin de la locution, pas une couture (A.17).
    contrat = Transcript(participants)
    contrat.add_locution("david", "J'ai 12")
    rejet("chunk sans espace de tête", lambda: contrat.extend_locution("34"))
    afficher(transcript, "après production incrémentale")

    section(4, "Silences : durée accumulée, invariants (A.13, A.15, A.17)")
    silence = transcript.add_silence()
    print(f"durée à la création : {silence.duration_ticks} ticks (pas de « silence ouvert »)")
    # Un silence sans durée est la frontière de production : il doit être le
    # dernier événement — la simulation a fixé sa durée pour positionner la
    # suite (A.15).
    rejet(
        "ajouter un événement après un silence sans durée",
        lambda: transcript.add_locution("david", "Salut."),
    )
    # Pas de durée accumulée, pas de dernier tick : l'annotation est refusée
    # tant que le silence n'a pas duré (A.17).
    rejet(
        "annotation sur un silence sans durée",
        lambda: transcript.add_annotation(
            AnnotationType.HAND_RAISE,
            "david",
            frozenset({"david", "alice"}),
        ),
    )
    transcript.extend_silence(21)
    # L'annotation se place structurellement sur le dernier tick de
    # l'événement (position dérivée, A.17) : le moteur a d'abord supprimé le
    # contenu qui suit le tick d'insertion (delete_after) — phase 2.
    transcript.add_annotation(
        AnnotationType.HAND_RAISE,
        "david",
        frozenset({"david", "alice"}),
    )
    print("David lève la main au tick 20 du silence (visible de David et du MJ)")
    transcript.extend_silence(20)  # 41 ticks = 4,1 s
    print(f"durée accumulée : {transcript.event(4).duration_ticks} ticks (4,1 s)")
    afficher(transcript, "après le silence")

    section(5, "Le présent partagé et le commit (A.14, A.17)")
    # Le présent avance par commit_to : tout ce qui précède devient le passé
    # immuable — c'est ce préfixe commité que l'append-only protège (III.6).
    transcript.commit_to(Marker(event_index=1, tick=1))
    present = transcript.present
    print(
        f"présent : ({present.event_index}, {present.tick}) — passé commité :",
        "événement 0 entier + événement 1 jusqu'au tick 1",
    )
    rejet(
        "faire reculer le présent",
        lambda: transcript.commit_to(Marker(event_index=0, tick=3)),
    )
    # Discipline de pile (A.17) : l'API ne porte que sur le dernier
    # événement — pour intervenir sur une locution dépassée, le moteur
    # supprime d'abord le contenu qui suit (delete_after), phase 2.
    rejet(
        "prolonger une locution quand le dernier événement est un silence",
        lambda: transcript.extend_locution(" encore"),
    )
    # Frontière de production (A.15) : à la frontière exacte (présent == fin
    # de l'événement), l'événement reste extensible — le moteur a diffusé
    # jusqu'à la fin du contenu généré et la génération continue (III.1).
    frontiere = Transcript(participants)
    loc_frontiere = frontiere.add_locution("charlie", "Bonjour.")
    frontiere.commit_to(Marker(event_index=0, tick=len(loc_frontiere.ticks)))
    frontiere.extend_locution(" tout le monde")
    print(f"extension à la frontière : « {frontiere.event(0).text} »")
    # Le présent traverse le silence : le marqueur est borné par la durée
    # accumulée.
    rejet(
        "marqueur au-delà de la durée du silence",
        lambda: transcript.commit_to(Marker(event_index=4, tick=99)),
    )
    transcript.commit_to(Marker(event_index=4, tick=20))
    present = transcript.present
    print(
        f"présent dans le silence : ({present.event_index}, {present.tick})",
        "— 20 ticks écoulés sur 41",
    )
    afficher(transcript, "présent à l'intérieur du silence")

    section(6, "Vues par participant : projection append-only (I.1, III.6)")
    views = {}
    for participant_id in ("alice", "benjamin", "charlie", "david"):
        view = ParticipantView(transcript, participant_id)
        view.apply_event(0)
        views[participant_id] = view
    view = views["david"]
    # La diffusion de la locution est progressive (III.1) : la vue avance
    # tick par tick ; l'extension du transcript ne déplace pas son présent.
    # Le présent démarre au tick 0 du projeté (fail-closed, A.17) : la
    # présentation ne rend que les ticks diffusés.
    view.extend_locution(3)
    print(f"diffusion partielle : « {view.locution_text_up_to(0)} »")
    for other in views.values():
        other.extend_locution(7)
    print(f"diffusion complète : « {view.locution_text_up_to(0)} »")
    # Le moteur diffuse dans l'ordre : projeter puis diffuser, événement par
    # événement (A.17) — la vue ne diffuse que son dernier événement projeté.
    for other in views.values():
        other.apply_event(1)
        other.extend_locution(14)  # ev1
        other.apply_event(2)
        other.extend_locution(6)  # ev2
        other.apply_event(3)
        other.extend_locution(10)  # ev3
        other.apply_event(4)  # ev4 (silence)
    # Le présent de la vue suit le marqueur de la vue, pas la durée accumulée
    # du transcript (A.13).
    view = views["david"]
    view.advance_silence(3)
    print(f"ticks de silence écoulés (vue de David) : {view.silence_elapsed_ticks(4)}")
    transcript.extend_silence(5)  # le transcript passe à 46 ticks
    print(
        "après extension du transcript (46 ticks) :",
        view.silence_elapsed_ticks(4),
        "— le présent de la vue ne bouge pas",
    )

    section(7, "Présentation : format texte par défaut (I.1, I.2, A.5, A.17)")
    # Les vues ne reçoivent que du contenu commité (III.6) : le présent
    # partagé commit d'abord le silence entier — le présent d'une vue ne peut
    # pas aller au-delà du présent partagé (A.14). Le contexte d'un
    # participant LLM inclurait la zone spéculative, construit par le moteur
    # depuis le transcript (III.2–III.3, A.17).
    transcript.commit_to(Marker(event_index=4, tick=transcript.event(4).duration_ticks))
    # Charlie continue de parler (production incrémentale, A.17) ; au dernier
    # tick diffusé, Benjamin demande un aparté secret au MJ (scénario I.2) —
    # l'annotation n'est visible que de Benjamin et d'Alice.
    transcript.add_locution("charlie", "J'accepte qu'on me bande les yeux")
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST,
        "benjamin",
        frozenset({"benjamin", "alice"}),
    )
    transcript.extend_locution(" mais pas qu'on me lie les mains.")
    for view in views.values():
        # Le dernier événement projeté est le silence : le moteur le diffuse
        # entièrement avant de projeter la locution suivante (A.17).
        view.advance_silence(46)  # ev4
        view.apply_event(5)
        view.extend_locution(28)  # ev5
    print("vue de chaque participant sur la scène complète :")
    for participant_id in ("alice", "benjamin", "charlie", "david"):
        print(f"  {participant_id} :")
        print(f"    {render_view(views[participant_id])}")

    section(8, "Interruption et jet de la spéculation (I.4, III.3, A.17)")
    # Le présent atteint la fin de la locution 5 ; Charlie commence une
    # nouvelle locution, et le moteur anticipe la suite en supposant que les
    # humains restent silencieux (III.3).
    transcript.commit_to(Marker(event_index=5, tick=len(transcript.event(5).ticks)))
    transcript.add_locution("charlie", "Et si on partait à la plage")
    # L'annotation se place structurellement sur le dernier tick de la
    # locution (A.17) — au-delà de la zone qui sera diffusée : elle sera
    # jetée par la coupure.
    transcript.add_annotation(
        AnnotationType.HAND_LOWER,
        "benjamin",
        transcript.all_participant_ids,
    )
    transcript.add_locution("benjamin", "Bonne idée.")  # spéculation (III.3)
    afficher(transcript, "spéculation en file")
    # Le présent avance dans la locution de Charlie...
    transcript.commit_to(Marker(event_index=6, tick=3))
    # ...et David coupe la parole : delete_after tronque la locution au
    # présent et jette la spéculation — l'opération unique qui unifie I.4
    # (interruption) et III.3 (jet du travail anticipé).
    rejet(
        "supprimer du contenu commité",
        lambda: transcript.delete_after(Marker(event_index=3, tick=1)),
    )
    transcript.delete_after(Marker(event_index=6, tick=3))
    afficher(transcript, "après l'interruption")
    print(
        f"locution tronquée : « {transcript.event(6).text} »",
        f"(annotations : {transcript.event(6).annotations} — celle du dernier tick est jetée)",
    )
    transcript.add_locution("david", "Attendez, j'ai une idée.")
    afficher(transcript, "après la prise de parole de David")

    section(9, "Pacing : durées dérivées des ticks (I.3, A.6, A.16)")
    ticks = transcript.event(0).ticks
    print(f"ticks de l'événement 0 : {ticks}")
    # Politique par défaut : 0,1 s par tick (uniforme).
    print(f"UniformPacing : {elapsed_seconds(ticks, UniformPacing())} s")

    class PacingFinDePhrase:
        # La politique reçoit l'index du tick et la liste complète des ticks
        # de la locution (A.16) : elle peut allonger le tick final (fin de
        # phrase). Le silence ne passe pas par la politique (I.3).

        def tick_duration(self, tick_index: int, ticks: Sequence[str]) -> float:
            return 0.3 if tick_index == len(ticks) - 1 else 0.1

    print(f"FinDePhrase (tick final à 0,3 s) : {elapsed_seconds(ticks, PacingFinDePhrase())} s")
    print(f"silence : {SILENCE_TICK_DURATION} s/tick — 0,5 s = {silence_ticks(0.5)} ticks")
    print()
    print("Fin de la démo. Le moteur (phase 2) pilotera ces opérations :")
    print("production incrémentale, commit du présent, interruptions, projections.")


if __name__ == "__main__":
    main()
