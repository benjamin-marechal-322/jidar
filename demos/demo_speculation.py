"""Le futur anticipé : ce que détient chaque participant (III.1, III.2, III.3, A.14, A.23, A.24)

Démo de la spéculation — table : Alice (MJ, humain), Benjamin (joueur
humain), Zorro et Yoko (joueurs LLM). La démo joue le moteur : commit,
filtrage, diffusion aux répliques, coupures — les participants « jouent »
par les structures de données que la démo tient pour eux.

Chaque participant détient une **réplique** : une instance du cœur du
transcript (A.24), mise à jour par les opérations du cœur filtrées par le
moteur (A.23) :
- la voie humaine reçoit le contenu commité seulement — append-only,
  jamais de troncature (III.6, A.23) ;
- la voie LLM reçoit le contenu commité et spéculatif — append +
  troncature, dès l'ajout (III.1, III.3, A.23).

Le contexte d'un participant LLM est le rendu de sa propre réplique
(A.14 rétracté : plus de « contexte construit par le moteur ») — un pari
raté jette la spéculation sans conséquence sur les données : la troncature
du moteur est réappliquée à la réplique au même marqueur du transcript
(III.2, A.24).

Exécution : uv run python demos/demo_speculation.py
"""

import sys

from jidar.transcript import (
    REVEAL_EVENT_ONLY,
    AnnotationType,
    EventType,
    GameState,
    Marker,
    Participant,
    ParticipantRole,
    Transcript,
    TranscriptCore,
    display_name,
    render_view,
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


HUMAINS = ("alice", "benjamin")
LLMS = ("zorro", "yoko")


def perspectives() -> None:
    """Panorama : ce que détient chaque participant à cet instant — une
    réplique locale dense, mise à jour par les opérations du cœur filtrées
    par le moteur (A.23, A.24) : la voie humaine le contenu commité
    (append-only), la voie LLM le contenu commité et spéculatif (append +
    troncature). Le contexte d'un participant LLM est le rendu de sa
    propre réplique (A.14 rétracté)."""
    present = scene.present
    print(f"présent partagé : ({present.event_index}, {present.tick}) — perspectives :")
    for participant_id in ("alice", "benjamin", "zorro", "yoko"):
        nom = display_name(scene, participant_id)
        voie = "humain, commité" if participant_id in HUMAINS else "LLM, commité + spéculatif"
        rendu = render_view(replicas[participant_id], participant_id)
        print(f"  {nom} ({voie}) : {rendu or '—'}")
    print(f"  état du monde : {afficher_etat(scene, scene.state)}")


def diffuser(voies, operation, state) -> None:
    """Le moteur filtre avant d'appeler les participants (A.23, A.24) : pour
    l'événement en cours (le dernier du transcript), chaque réplique reçoit
    soit l'opération d'ajout (événement porté — visible, ou révélation
    d'aparté, I.8), soit `skip_event` (slot vide : la réplique reste
    dense, la position est l'index du transcript)."""
    for participant_id in voies:
        replica = replicas[participant_id]
        if scene.projects_to(scene.event(len(scene) - 1), participant_id):
            operation(replica, state)
        else:
            replica.skip_event()


def main() -> None:
    global scene, replicas
    participants = [
        Participant(id="alice", name="Alice", role=ParticipantRole.GAME_MASTER),
        Participant(id="benjamin", name="Benjamin", role=ParticipantRole.PLAYER),
        Participant(id="zorro", name="Zorro", role=ParticipantRole.PLAYER),
        Participant(id="yoko", name="Yoko", role=ParticipantRole.PLAYER),
    ]
    scene = Transcript(participants)
    # Chaque participant détient sa réplique : une instance du cœur,
    # autonome (copies locales, aucune référence au transcript moteur) et
    # sans présent — le présent est un effet interne du transcript (A.23).
    replicas = {p.id: TranscriptCore(participants) for p in participants}

    section(
        1,
        "La locution commitée du MJ : les quatre répliques convergent (A.14, A.23)",
    )
    # La MJ prend la parole : le moteur ajoute la locution — les répliques
    # LLM la reçoivent dès l'ajout (anticipation, A.23) ; le moteur commit
    # puis diffuse aux répliques humaines (append-only, A.23).
    etat = scene.state
    e0 = scene.add_locution("alice", "Allons au marché.")
    diffuser(
        LLMS,
        lambda r, s: r.add_locution("alice", "Allons au marché.", state=s),
        etat,
    )
    scene.commit_to(Marker(event_index=0, tick=len(e0.ticks)))
    diffuser(
        HUMAINS,
        lambda r, s: r.add_locution("alice", "Allons au marché.", state=s),
        etat,
    )
    afficher(scene, "scène — locution commitée")
    perspectives()

    section(
        2,
        "L'anticipation : la zone spéculative des répliques LLM (III.1, III.2, III.3, A.23)",
    )
    # Le segment de Yoko (LLM) est généré en avance sur la diffusion
    # (III.1) ; le moteur anticipe la suite sous l'hypothèse optimiste
    # qu'aucun humain n'agira (III.3) : la queue non diffusée de la
    # locution, un silence simulé (III.2) et l'action de Zorro résolue par
    # la simulation. Les répliques LLM reçoivent tout dès l'ajout (A.23) ;
    # les répliques humaines, rien : le présent est à mi-locution, rien de
    # complet n'est commité au-delà de l'événement 0.
    etat_e1 = scene.state
    scene.add_locution("yoko", "Bonne idée, j'y vais.")
    diffuser(
        LLMS,
        lambda r, s: r.add_locution("yoko", "Bonne idée, j'y vais.", state=s),
        etat_e1,
    )
    # La diffusion réelle a avancé de 3 ticks dans la locution de Yoko :
    # le présent partagé est à mi-locution — l'événement frontalier
    # chevauche la frontière (A.14).
    scene.commit_to(Marker(event_index=1, tick=3))
    etat = scene.state
    scene.add_silence(10)
    diffuser(LLMS, lambda r, s: r.add_silence(10, state=s), etat)
    etat = scene.state
    scene.add_annotation(AnnotationType.HAND_RAISE, "zorro", scene.all_participant_ids)
    for participant_id in LLMS:
        replicas[participant_id].add_annotation(
            AnnotationType.HAND_RAISE, "zorro", scene.all_participant_ids
        )
    afficher(scene, "scène — présent à mi-locution de Yoko, la queue est spéculative")
    perspectives()

    section(
        3,
        "Le pari est raté : la coupure jette la spéculation, l'état est replié (III.3, I.4, A.22)",
    )
    # L'hypothèse optimiste est démentie : Benjamin (humain) lève la main
    # (II.2 — il ne coupe pas directement, il lève la main). Le moteur jette
    # tout le travail anticipé en aval (III.3) et ancre l'action humaine au
    # présent (I.4, A.17).
    print(f"  état avant coupure : {afficher_etat(scene, scene.state)}")
    marqueur = scene.present
    scene.delete_after(marqueur)
    # La troncature du moteur est réappliquée aux répliques au même marqueur
    # du transcript, tel quel (III.2, A.24) : la locution de Yoko est
    # tronquée au présent, le silence spéculatif (avec la main de Zorro)
    # est jeté. Les répliques humaines ne l'ont jamais reçu — le marqueur
    # est au-delà de leur queue : no-op (append-only, A.23).
    for replica in replicas.values():
        replica.delete_after(marqueur)
    print(f"  état après coupure (rollback A.22) : {afficher_etat(scene, scene.state)}")
    # La coupure commit la part diffusée de la locution de Yoko — le passé
    # immuable (A.14) : le moteur la diffuse aux répliques humaines qui ne
    # la portaient pas encore — append en queue (append-only, A.23), avec
    # le texte tronqué comme base (A.14).
    tronquee = scene.event(1)
    for participant_id in HUMAINS:
        replicas[participant_id].add_locution("yoko", tronquee.text, state=etat_e1)
    # La main de Benjamin est ancrée au présent : commitée, elle est
    # diffusée à toutes les répliques (append-only).
    scene.add_annotation(AnnotationType.HAND_RAISE, "benjamin", scene.all_participant_ids)
    for participant_id, replica in replicas.items():
        replica.add_annotation(
            AnnotationType.HAND_RAISE, "benjamin", scene.all_participant_ids
        )
    print(f"  état après annotation : {afficher_etat(scene, scene.state)}")
    afficher(scene, "scène — Yoko tronquée au présent, spéculation jetée")
    perspectives()

    section(4, "Consécration : la parole humaine réelle, données convergées (II.2, I.7)")
    # La convention de la main levée (II.2) : la parole cède — Benjamin
    # prend la parole (locution humaine réelle) puis baisse la main (I.7).
    # La suite de Yoko serait régénérée par le moteur dans un nouveau
    # segment avec l'annotation en contexte (latence sèche, III.3) —
    # travail LLM, phase 4.
    etat = scene.state
    e3 = scene.add_locution("benjamin", "Un instant.")
    diffuser(LLMS, lambda r, s: r.add_locution("benjamin", "Un instant.", state=s), etat)
    scene.commit_to(Marker(event_index=2, tick=len(e3.ticks)))
    diffuser(HUMAINS, lambda r, s: r.add_locution("benjamin", "Un instant.", state=s), etat)
    scene.add_annotation(AnnotationType.HAND_LOWER, "benjamin", scene.all_participant_ids)
    for participant_id, replica in replicas.items():
        replica.add_annotation(
            AnnotationType.HAND_LOWER, "benjamin", scene.all_participant_ids
        )
    afficher(scene, "scène finale — tout est commité")
    perspectives()

    section(5, "L'aparté : slots vides et révélation (I.8, A.24)")
    # Un aparté secret entre la MJ et Zorro (I.8) : les événements de
    # l'aparté ne sont portés que par les répliques des participants de
    # l'aparté — les autres répliques reçoivent `skip_event` (slots vides,
    # densité : la position reste l'index du transcript, A.24) ; la fin
    # d'aparté à révélation non nulle est portée par toutes les répliques
    # (le marqueur de révélation, I.8). Le moteur commit chaque événement
    # de l'aparté au fil de la diffusion.
    aside_ids = frozenset({"alice", "zorro"})
    aside_payload = {"participants": ["alice", "zorro"]}
    etat = scene.state
    scene.add_event(
        EventType.ASIDE_START, visibility=aside_ids, payload=aside_payload
    )
    diffuser(
        LLMS,
        lambda r, s: r.add_event(
            EventType.ASIDE_START, visibility=aside_ids, payload=aside_payload, state=s
        ),
        etat,
    )
    scene.commit_to(Marker(event_index=3, tick=1))
    diffuser(
        HUMAINS,
        lambda r, s: r.add_event(
            EventType.ASIDE_START, visibility=aside_ids, payload=aside_payload, state=s
        ),
        etat,
    )
    etat = scene.state
    scene.add_locution("alice", "Zorro, couvre-toi la tête.", visibility=aside_ids)
    diffuser(
        LLMS,
        lambda r, s: r.add_locution(
            "alice", "Zorro, couvre-toi la tête.", visibility=aside_ids, state=s
        ),
        etat,
    )
    scene.commit_to(Marker(event_index=4, tick=len(scene.event(4).ticks)))
    diffuser(
        HUMAINS,
        lambda r, s: r.add_locution(
            "alice", "Zorro, couvre-toi la tête.", visibility=aside_ids, state=s
        ),
        etat,
    )
    etat = scene.state
    scene.add_event(
        EventType.ASIDE_END,
        visibility=aside_ids,
        payload={"reveal_level": REVEAL_EVENT_ONLY, "reveal_participants": ["alice", "zorro"]},
    )
    diffuser(
        LLMS,
        lambda r, s: r.add_event(
            EventType.ASIDE_END,
            visibility=aside_ids,
            payload={"reveal_level": REVEAL_EVENT_ONLY, "reveal_participants": ["alice", "zorro"]},
            state=s,
        ),
        etat,
    )
    scene.commit_to(Marker(event_index=5, tick=1))
    diffuser(
        HUMAINS,
        lambda r, s: r.add_event(
            EventType.ASIDE_END,
            visibility=aside_ids,
            payload={"reveal_level": REVEAL_EVENT_ONLY, "reveal_participants": ["alice", "zorro"]},
            state=s,
        ),
        etat,
    )
    # Densité des répliques : les index des slots sont ceux du transcript —
    # les répliques de Benjamin et Yoko portent des slots vides aux indices
    # 3 et 4 (l'aparté invisible), et le marqueur de révélation à l'index 5.
    for participant_id in ("alice", "benjamin", "zorro", "yoko"):
        slots = [e is not None for e in replicas[participant_id].events]
        print(f"  réplique de {display_name(scene, participant_id)} : slots {slots}")
    afficher(scene, "scène — aparté terminé, révélation commitée")
    perspectives()
    print()
    print("Fin de la démo. Le moteur (phase 2) pilotera ces opérations :")
    print("anticipation (III.3), diffusion réelle (II.1), régénération (III.3).")


if __name__ == "__main__":
    main()
