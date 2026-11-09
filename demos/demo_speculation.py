"""Le futur anticipé : ce que détient chaque participant (spec I.3, III.1 à III.3)

Démo de la spéculation — table : Alice (MJ, humain), Benjamin (joueur
humain), Zorro et Yoko (joueurs LLM). La démo joue le moteur : commit,
filtrage, diffusion aux répliques, coupures — les participants « jouent »
par les structures de données que la démo tient pour eux.

Chaque participant détient une **copie du transcript** (sa « réplique »,
conception 2.7) : une instance du cœur, mise à jour par les opérations
que le moteur lui transmet (conception 3.2) :
- la voie humaine reçoit le contenu commité seulement — append-only,
  jamais de troncature (III.6, conception 3) ;
- la voie LLM reçoit le contenu commité et spéculatif — append +
  troncature, dès l'ajout (III.1, III.3, conception 3).

Le contexte d'un participant LLM est le rendu de sa propre réplique — un
pari raté jette la spéculation sans conséquence sur les données : la troncature
du moteur est réappliquée à la réplique au même marqueur du transcript
(III.2, conception 2.7).

Exécution : uv run python demos/demo_speculation.py
"""

from demo_helpers import canonical_content, section, show, show_state

from jidar.transcript import (
    REVEAL_EVENT_ONLY,
    AnnotationType,
    EventType,
    Marker,
    Participant,
    ParticipantRole,
    Transcript,
    TranscriptCore,
    display_name,
    render_view,
)

HUMANS = ("alice", "benjamin")
LLMS = ("zorro", "yoko")


def perspectives() -> None:
    """Panorama : ce que détient chaque participant à cet instant — une
    réplique locale dense, mise à jour par les opérations du cœur filtrées
    par le moteur (conception 3, 2.7) : la voie humaine le contenu commité
    (append-only), la voie LLM le contenu commité et spéculatif (append +
    troncature). Le contexte d'un participant LLM est le rendu de sa
    propre réplique."""
    present = scene.present
    print(f"présent partagé : ({present.event_index}, {present.boundary}) — perspectives :")
    for participant_id in ("alice", "benjamin", "zorro", "yoko"):
        name = display_name(scene, participant_id)
        lane = "humain, commité" if participant_id in HUMANS else "LLM, commité + spéculatif"
        rendered = render_view(replicas[participant_id], participant_id)
        print(f"  {name} ({lane}) : {rendered or '—'}")
    print(f"  état du monde : {show_state(scene, scene.state)}")


def diffuse(lanes, operation) -> None:
    """Le moteur filtre avant d'appeler les participants (conception 3, 2.7) : pour
    l'événement en cours (le dernier du transcript), chaque réplique reçoit
    soit l'opération d'ajout (événement porté — visible, ou révélation
    d'aparté, I.8), soit `skip_event` (slot vide : la réplique reste
    dense, la position est l'index du transcript). Chaque réplique
    snapshot l'état de ses événements par elle-même (conception 2.6)."""
    for participant_id in lanes:
        replica = replicas[participant_id]
        if scene.projects_to(scene.event(len(scene) - 1), participant_id):
            operation(replica)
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
    # sans présent — le présent est un effet interne du transcript (conception 3).
    replicas = {p.id: TranscriptCore(participants) for p in participants}

    section(
        1,
        "La locution commitée du MJ : les quatre répliques convergent (conception 2.4, 3)",
    )
    # La MJ prend la parole : le moteur ajoute la locution — les répliques
    # LLM la reçoivent dès l'ajout (anticipation, conception 3) ; le moteur commit
    # puis diffuse aux répliques humaines (append-only, conception 3).
    e0 = scene.add_locution("alice", "Allons au marché.")
    diffuse(LLMS, lambda r: r.add_locution("alice", *canonical_content("Allons au marché.")))
    scene.commit_to(Marker(event_index=0, boundary=len(e0.ticks)))
    diffuse(HUMANS, lambda r: r.add_locution("alice", *canonical_content("Allons au marché.")))
    show(scene, "scène — locution commitée")
    perspectives()

    section(
        2,
        "L'anticipation : la zone spéculative des répliques LLM (spec III.1 à III.3)",
    )
    # Le segment de Yoko (LLM) est généré en avance sur la diffusion
    # (III.1) ; le moteur anticipe la suite sous l'hypothèse optimiste
    # qu'aucun humain n'agira (III.3) : la queue non diffusée de la
    # locution, un silence simulé (III.2) et l'action de Zorro résolue par
    # la simulation. Les répliques LLM reçoivent tout dès l'ajout (conception 3) ;
    # les répliques humaines, rien : le présent est à mi-locution, rien de
    # complet n'est commité au-delà de l'événement 0.
    scene.add_locution("yoko", "Bonne idée, j'y vais.")
    diffuse(LLMS, lambda r: r.add_locution("yoko", *canonical_content("Bonne idée, j'y vais.")))
    # La diffusion réelle a avancé de 3 ticks dans la locution de Yoko :
    # le présent partagé est à mi-locution — l'événement frontalier
    # chevauche la frontière (conception 2.4).
    scene.commit_to(Marker(event_index=1, boundary=3))
    scene.add_silence(10)
    diffuse(LLMS, lambda r: r.add_silence(10))
    scene.add_annotation(AnnotationType.HAND_RAISE, "zorro", scene.all_participant_ids)
    for participant_id in LLMS:
        replicas[participant_id].add_annotation(
            AnnotationType.HAND_RAISE, "zorro", scene.all_participant_ids
        )
    show(scene, "scène — présent à mi-locution de Yoko, la queue est spéculative")
    perspectives()

    section(
        3,
        "Le pari est raté : la coupure jette la spéculation, l'état est replié (spec III.3)",
    )
    # L'hypothèse optimiste est démentie : Benjamin (humain) lève la main
    # (II.2 — il ne coupe pas directement, il lève la main). Le moteur jette
    # tout le travail anticipé en aval (III.3) et ancre l'action humaine au
    # présent (I.4, conception 2.4).
    print(f"  état avant coupure : {show_state(scene, scene.state)}")
    marker = scene.present
    scene.delete_after(marker)
    # La troncature du moteur est réappliquée aux répliques au même marqueur
    # du transcript, tel quel (III.2, conception 2.7) : la locution de Yoko est
    # tronquée au présent, le silence spéculatif (avec la main de Zorro)
    # est jeté. Les répliques humaines ne l'ont jamais reçu — le marqueur
    # est au-delà de leur queue : no-op (append-only, conception 3).
    for replica in replicas.values():
        replica.delete_after(marker)
    print(f"  état après coupure (repli) : {show_state(scene, scene.state)}")
    # La coupure commit la part diffusée de la locution de Yoko — le passé
    # immuable (conception 2.4) : le moteur la diffuse aux répliques humaines qui ne
    # la portaient pas encore — append en queue (append-only, conception 3), avec
    # le texte tronqué comme base (conception 2.4) ; la réplique snapshot l'état de
    # ses événements par elle-même (conception 2.6).
    truncated = scene.event(1)
    for participant_id in HUMANS:
        replicas[participant_id].add_locution("yoko", truncated.text, truncated.cuts)
    # La main de Benjamin est ancrée au présent : commitée, elle est
    # diffusée à toutes les répliques (append-only).
    scene.add_annotation(AnnotationType.HAND_RAISE, "benjamin", scene.all_participant_ids)
    for participant_id, replica in replicas.items():
        replica.add_annotation(
            AnnotationType.HAND_RAISE, "benjamin", scene.all_participant_ids
        )
    print(f"  état après annotation : {show_state(scene, scene.state)}")
    show(scene, "scène — Yoko tronquée au présent, spéculation jetée")
    perspectives()

    section(4, "Consécration : la parole humaine réelle, données convergées (II.2, I.7)")
    # La convention de la main levée (II.2) : la parole cède — Benjamin
    # prend la parole (locution humaine réelle) puis baisse la main (I.7).
    # La suite de Yoko serait régénérée par le moteur dans un nouveau
    # segment avec l'annotation en contexte (latence sèche, III.3) —
    # travail LLM, phase 4.
    e3 = scene.add_locution("benjamin", "Un instant.")
    diffuse(LLMS, lambda r: r.add_locution("benjamin", *canonical_content("Un instant.")))
    scene.commit_to(Marker(event_index=2, boundary=len(e3.ticks)))
    diffuse(HUMANS, lambda r: r.add_locution("benjamin", *canonical_content("Un instant.")))
    scene.add_annotation(AnnotationType.HAND_LOWER, "benjamin", scene.all_participant_ids)
    for participant_id, replica in replicas.items():
        replica.add_annotation(
            AnnotationType.HAND_LOWER, "benjamin", scene.all_participant_ids
        )
    show(scene, "scène finale — tout est commité")
    perspectives()

    section(5, "L'aparté : slots vides et révélation (I.8, conception 2.7)")
    # Un aparté secret entre la MJ et Zorro (I.8) : les événements de
    # l'aparté ne sont portés que par les répliques des participants de
    # l'aparté — les autres répliques reçoivent `skip_event` (slots vides,
    # densité : la position reste l'index du transcript, conception 2.7) ; la fin
    # d'aparté à révélation non nulle est portée par toutes les répliques
    # (le marqueur de révélation, I.8). Le moteur commit chaque événement
    # de l'aparté au fil de la diffusion.
    aside_ids = frozenset({"alice", "zorro"})
    aside_payload = {"participants": ["alice", "zorro"]}
    scene.add_event(
        EventType.ASIDE_START, visibility=aside_ids, payload=aside_payload
    )
    diffuse(
        LLMS,
        lambda r: r.add_event(
            EventType.ASIDE_START, visibility=aside_ids, payload=aside_payload
        ),
    )
    scene.commit_to(Marker(event_index=3, boundary=1))
    diffuse(
        HUMANS,
        lambda r: r.add_event(
            EventType.ASIDE_START, visibility=aside_ids, payload=aside_payload
        ),
    )
    scene.add_locution("alice", "Zorro, couvre-toi la tête.", visibility=aside_ids)
    diffuse(
        LLMS,
        lambda r: r.add_locution(
            "alice", *canonical_content("Zorro, couvre-toi la tête."), visibility=aside_ids
        ),
    )
    scene.commit_to(Marker(event_index=4, boundary=len(scene.event(4).ticks)))
    diffuse(
        HUMANS,
        lambda r: r.add_locution(
            "alice", *canonical_content("Zorro, couvre-toi la tête."), visibility=aside_ids
        ),
    )
    scene.add_event(
        EventType.ASIDE_END,
        visibility=aside_ids,
        payload={"reveal_level": REVEAL_EVENT_ONLY, "reveal_participants": ["alice", "zorro"]},
    )
    diffuse(
        LLMS,
        lambda r: r.add_event(
            EventType.ASIDE_END,
            visibility=aside_ids,
            payload={"reveal_level": REVEAL_EVENT_ONLY, "reveal_participants": ["alice", "zorro"]},
        ),
    )
    scene.commit_to(Marker(event_index=5, boundary=1))
    diffuse(
        HUMANS,
        lambda r: r.add_event(
            EventType.ASIDE_END,
            visibility=aside_ids,
            payload={"reveal_level": REVEAL_EVENT_ONLY, "reveal_participants": ["alice", "zorro"]},
        ),
    )
    # Densité des répliques : les index des slots sont ceux du transcript —
    # les répliques de Benjamin et Yoko portent des slots vides aux indices
    # 3 et 4 (l'aparté invisible), et le marqueur de révélation à l'index 5.
    for participant_id in ("alice", "benjamin", "zorro", "yoko"):
        slots = [e.type is not EventType.SKIP for e in replicas[participant_id].events]
        print(f"  réplique de {display_name(scene, participant_id)} : slots {slots}")
    show(scene, "scène — aparté terminé, révélation commitée")
    perspectives()
    print()
    print("Fin de la démo. Le moteur (phase 2) pilotera ces opérations :")
    print("anticipation (III.3), diffusion réelle (II.1), régénération (III.3).")


if __name__ == "__main__":
    main()
