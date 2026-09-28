"""Le futur anticipé : ce que détient chaque participant (III.1, III.2, III.3, A.14)

Démo de la spéculation — table : Alice (MJ, humain), Benjamin (joueur humain),
Zorro et Yoko (joueurs LLM). La démo joue le moteur : commit, projection,
diffusion tick par tick, construction des contextes, coupures — les
participants « jouent » par les structures de données que la démo tient pour
eux.

Deux lectures du transcript coexistent (A.14) :
- un participant humain détient une vue (ParticipantView) : append-only,
  contenu commité seulement — le présent partagé borne le présent de la
  vue (III.6, A.14, A.21) ;
- un participant LLM n'a pas de vue : son contexte est reconstruit par le
  moteur depuis le transcript à chaque appel (préfixe commité + zone
  spéculative, filtrage de visibilité, III.1, III.2, III.3, A.14) : rien
  n'est stocké côté LLM, le contexte est dérivé — un pari raté jette la
  spéculation sans conséquence sur les données (III.3).

Exécution : uv run python demos/demo_speculation.py
"""

import sys

from jidar.transcript import (
    SILENCE_TICK_DURATION,
    Annotation,
    AnnotationType,
    Event,
    EventType,
    GameState,
    Marker,
    Participant,
    ParticipantRole,
    ParticipantView,
    TextFormat,
    Transcript,
    display_name,
    render_view,
)

# Le terminal Windows peut être en page de code locale (cp1252) : on force
# UTF-8 pour l'affichage des accents et guillemets typographiques.
sys.stdout.reconfigure(encoding="utf-8")

FMT = TextFormat()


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


def afficher_etat(transcript: Transcript, state: GameState) -> str:
    """Affiche compactement l'état du monde (A.22) : mains levées, demandes
    d'aparté en attente, aparté en cours, accès aux documents. L'état est
    l'état du monde — le filtrage de visibilité se fait à la consommation."""
    mains = ", ".join(sorted(display_name(transcript, p) for p in state.hands_raised))
    demandes = ", ".join(sorted(display_name(transcript, p) for p in state.aside_requests))
    aparte = ", ".join(sorted(display_name(transcript, p) for p in state.aside))
    documents = ", ".join(
        f"{doc} -> {display_name(transcript, p)}" for doc, p in sorted(state.documents)
    )
    return (
        f"mains : {mains or '—'} | demandes : {demandes or '—'} "
        f"| aparté : {aparte or 'aucun'} | documents : {documents or '—'}"
    )


def _texte_locution(event: Event, from_tick: int, to_tick: int) -> str:
    """Texte des ticks [from_tick, to_tick) d'une locution, par les bornes
    des ticks fermés (A.20)."""
    debut = event.cuts[from_tick - 1] if from_tick > 0 else 0
    fin = event.cuts[to_tick - 1] if to_tick < event.duration_ticks else len(event.text)
    return event.text[debut:fin].strip()


def _texte_annotation(annotation: Annotation, transcript: Transcript) -> str:
    name = display_name(transcript, annotation.author)
    if annotation.type is AnnotationType.HAND_RAISE:
        return FMT.hand_raise.format(name=name)
    if annotation.type is AnnotationType.HAND_LOWER:
        return FMT.hand_lower.format(name=name)
    raise ValueError(f"annotation non rendue : {annotation.type.value}")


def _rendu(
    transcript: Transcript,
    event: Event,
    participant_id: str,
    from_tick: int,
    to_tick: int,
) -> str | None:
    """Rendu d'une portion d'événement (ticks [from_tick, to_tick)) pour un
    participant LLM : marqueurs du format texte par défaut (I.1),
    annotations visibles rendues en fin de portion — la couture exacte au
    tick relève de la présentation (A.4)."""
    if to_tick <= from_tick:
        return None
    if event.type is EventType.LOCUTION:
        texte = _texte_locution(event, from_tick, to_tick)
        if not texte:
            return None
        pieces = [FMT.locution.format(name=display_name(transcript, event.speaker))]
        pieces.append(texte)
    elif event.type is EventType.SILENCE:
        pieces = [FMT.silence.format(seconds=(to_tick - from_tick) * SILENCE_TICK_DURATION)]
    else:
        raise ValueError(f"événement non rendu : {event.type.value}")
    for position in sorted(event.annotations):
        if from_tick <= position < to_tick:
            visibles = sorted(
                (a for a in event.annotations[position] if participant_id in a.visibility),
                key=lambda a: a.author,
            )
            pieces.extend(_texte_annotation(a, transcript) for a in visibles)
    return " ".join(pieces)


def contexte_llm(transcript: Transcript, participant_id: str) -> tuple[str, str]:
    """Contexte d'un participant LLM, reconstruit depuis le transcript
    (A.14) : le moteur reconstruit ce contexte à chaque appel — la démo le
    mime. Renvoie (partie commitée, zone spéculative), coupés au présent
    partagé : l'événement frontalier peut chevaucher la frontière — sa queue
    non diffusée est spéculative (A.14)."""
    present = transcript.present
    committe: list[str] = []
    speculatif: list[str] = []
    for index, event in enumerate(transcript.events):
        if participant_id not in event.visibility:
            continue
        if index < present.event_index:
            piece = _rendu(transcript, event, participant_id, 0, event.duration_ticks)
            if piece:
                committe.append(piece)
        elif index > present.event_index:
            piece = _rendu(transcript, event, participant_id, 0, event.duration_ticks)
            if piece:
                speculatif.append(piece)
        else:
            # L'événement frontalier chevauche la frontière : sa queue non
            # diffusée est spéculative (A.14).
            piece = _rendu(transcript, event, participant_id, 0, present.tick)
            if piece:
                committe.append(piece)
            piece = _rendu(
                transcript, event, participant_id, present.tick, event.duration_ticks
            )
            if piece:
                speculatif.append(piece)
    return " ".join(committe), " ".join(speculatif)


def perspectives(scene: Transcript, vues: dict[str, ParticipantView]) -> None:
    """Panorama : ce que détient chaque participant à cet instant — un
    humain détient sa vue (contenu commité seulement, III.6/A.14), un LLM
    son contexte reconstruit depuis le transcript (préfixe commité + zone
    spéculative, A.14)."""
    present = scene.present
    print(f"présent partagé : ({present.event_index}, {present.tick}) — perspectives :")
    for participant_id in ("alice", "benjamin", "zorro", "yoko"):
        nom = display_name(scene, participant_id)
        if participant_id in vues:
            print(f"  {nom} (humain, vue) : {render_view(vues[participant_id]) or '—'}")
        else:
            committe, speculatif = contexte_llm(scene, participant_id)
            print(f"  {nom} (LLM, contexte) :")
            print(f"    commité : {committe or '—'}")
            print(f"    spéculatif : {speculatif or '—'}")
    print(f"  état du monde : {afficher_etat(scene, scene.state)}")


def main() -> None:
    section(
        1,
        "La locution commitée du MJ : les quatre participants perçoivent le même contenu (A.14)",
    )
    # Zorro et Yoko sont des participants LLM : le moteur génère leurs
    # locutions (III.1). Alice et Benjamin sont humains : ils tiennent une
    # vue (ParticipantView) ; Zorro et Yoko n'ont pas de vue — le moteur
    # reconstruit leur contexte depuis le transcript (A.14).
    participants = [
        Participant(id="alice", name="Alice", role=ParticipantRole.GAME_MASTER),
        Participant(id="benjamin", name="Benjamin", role=ParticipantRole.PLAYER),
        Participant(id="zorro", name="Zorro", role=ParticipantRole.PLAYER),
        Participant(id="yoko", name="Yoko", role=ParticipantRole.PLAYER),
    ]
    scene = Transcript(participants)
    vues = {
        "alice": ParticipantView(scene, "alice"),
        "benjamin": ParticipantView(scene, "benjamin"),
    }
    # La MJ prend la parole : le moteur commit et diffuse à tous (I.3).
    e0 = scene.add_locution("alice", "Allons au marché.")
    scene.commit_to(Marker(event_index=0, tick=len(e0.ticks)))
    for vue in vues.values():
        vue.apply_event(0, e0)
        vue.extend_locution(len(e0.ticks))
    afficher(scene, "scène — locution commitée")
    perspectives(scene, vues)

    section(
        2,
        "L'anticipation : la zone spéculative des contextes LLM (III.1, III.2, III.3, A.14)",
    )
    # Le segment de Yoko (LLM) est généré en avance sur la diffusion (III.1) ;
    # le moteur anticipe la suite sous l'hypothèse optimiste qu'aucun humain
    # n'agira (III.3) : la queue non diffusée de la locution, un silence
    # simulé (III.2) et l'action de Zorro résolue par la simulation. Aucune
    # action humaine dans la zone spéculative — le pari ne porte que sur
    # l'incertitude humaine (III.3).
    e1 = scene.add_locution("yoko", "Bonne idée, j'y vais.")
    # La diffusion réelle a avancé de 3 ticks dans la locution de Yoko :
    # le présent partagé est à mi-locution — l'événement frontalier
    # chevauche la frontière (A.14).
    scene.commit_to(Marker(event_index=1, tick=3))
    scene.add_silence(10)
    scene.add_annotation(AnnotationType.HAND_RAISE, "zorro", scene.all_participant_ids)
    for vue in vues.values():
        vue.apply_event(1, e1)
        vue.extend_locution(3)
    afficher(scene, "scène — présent à mi-locution de Yoko, la queue est spéculative")
    perspectives(scene, vues)

    section(
        3,
        "Le pari est raté : la coupure jette la spéculation, l'état est replié (III.3, I.4, A.22)",
    )
    # L'hypothèse optimiste est démentie : Benjamin (humain) lève la main
    # (II.2 — il ne coupe pas directement, il lève la main). Le moteur jette
    # tout le travail anticipé en aval (III.3) et ancre l'action humaine au
    # présent (I.4, A.17).
    print(f"  état avant coupure : {afficher_etat(scene, scene.state)}")
    scene.delete_after(scene.present)
    # La locution de Yoko est tronquée au présent : le texte tronqué
    # normalisé est la nouvelle base (A.14) — la queue non diffusée et le
    # silence spéculatif (avec la main de Zorro) sont jetés, l'état du monde
    # est replié (A.22). La coupure est au présent partagé — au présent des
    # vues, clampées à ce même présent en §2 : rien à propager par
    # truncate_to (III.6, A.21).
    print(f"  état après coupure (rollback A.22) : {afficher_etat(scene, scene.state)}")
    scene.add_annotation(AnnotationType.HAND_RAISE, "benjamin", scene.all_participant_ids)
    print(f"  état après annotation : {afficher_etat(scene, scene.state)}")
    afficher(scene, "scène — Yoko tronquée au présent, spéculation jetée")
    perspectives(scene, vues)

    section(4, "Consécration : la parole humaine réelle, données convergées (II.2, I.7)")
    # La convention de la main levée (II.2) : la parole cède — Benjamin prend
    # la parole (locution humaine réelle) puis baisse la main (I.7). La suite
    # de Yoko serait régénérée par le moteur dans un nouveau segment avec
    # l'annotation en contexte (latence sèche, III.3) — travail LLM, phase 4.
    e3 = scene.add_locution("benjamin", "Un instant.")
    scene.commit_to(Marker(event_index=2, tick=len(e3.ticks)))
    for vue in vues.values():
        vue.apply_event(2, e3)
        vue.extend_locution(len(e3.ticks))
    scene.add_annotation(AnnotationType.HAND_LOWER, "benjamin", scene.all_participant_ids)
    afficher(scene, "scène finale — tout est commité")
    perspectives(scene, vues)
    print()
    print("Fin de la démo. Le moteur (phase 2) pilotera ces opérations :")
    print("anticipation (III.3), diffusion réelle (II.1), régénération (III.3).")


if __name__ == "__main__":
    main()
