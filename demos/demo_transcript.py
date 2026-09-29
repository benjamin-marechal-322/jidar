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
    INITIAL_STATE,
    SILENCE_TICK_DURATION,
    AnnotationType,
    Document,
    EventType,
    FakeNumberConverter,
    GameState,
    Marker,
    Participant,
    ParticipantRole,
    Transcript,
    TranscriptCore,
    UniformPacing,
    display_name,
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


def afficher_etat(transcript: Transcript, state: GameState) -> str:
    """Affiche compactement l'état du jeu (A.22) : mains levées, demandes
    d'aparté en attente, aparté en cours, accès aux documents."""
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
    converter = FakeNumberConverter()
    transcript = Transcript(participants, number_converter=converter)
    print(f"participants : {', '.join(p.name for p in transcript.participants.values())}")
    print(f"MJ : {transcript.game_master().name}")
    afficher(transcript, "transcript initial")
    # Les répliques des participants (I.1, III.6, A.23, A.24) : une
    # instance du cœur du transcript par participant — un slot par
    # événement du transcript (la position est l'index du transcript),
    # aucun présent, aucune logique de visibilité. Le moteur est l'unique
    # écrivain : il filtre avant d'appeler les participants (événement
    # porté → opération d'ajout, événement non porté → `skip_event`) et ne
    # diffuse aux humains que le contenu commité (append-only, jamais de
    # troncature). Les sections suivantes jouent ce rôle du moteur.
    replicas = {
        p.id: TranscriptCore(participants, number_converter=converter) for p in participants
    }

    section(2, "Locution : normalisation, points de coupure, ticks (I.2, A.1)")
    event = transcript.add_locution("charlie", "  J'aime les chatons  ")
    # Normalisation (A.4) : espaces multiples supprimés ; le texte est coupé
    # en ticks selon la famille complète — un tick par son voyelle atteint.
    print(f"texte normalisé : « {event.text} »")
    print(f"ticks : {event.ticks}")
    print(f"bornes des ticks fermés : {event.cuts} (dernière = fin du texte, A.20)")
    print(f"durée portée par l'événement : {event.duration_ticks} ticks (stockée, A.19)")
    # Un nombre est converti avant le découpage (I.3) : c'est le texte parlé
    # (celui du convertisseur) qui est coupé.
    code = transcript.add_locution("david", "Le code est 1234")
    print(f"« Le code est 1234 » -> « {code.text} » -> {code.ticks}")
    # Le tick absolu est stocké sur l'événement à l'insertion (somme des
    # durées précédentes, A.19).
    print(f"tick absolu de l'événement 1 : {transcript.absolute_tick(1)}")
    # Le présent est toujours à (-1, 0) : les locutions sont spéculatives —
    # les répliques humaines ne reçoivent que le contenu commité (A.23) :
    # rien à diffuser pour l'instant.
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

    section(4, "Silences : durée initiale et accumulée, invariants (A.13, A.17, A.19)")
    # A.19 : la durée du silence est strictement positive dès la création —
    # plus de « silence sans durée » (A.15 rétracté).
    silence = transcript.add_silence(21)
    print(f"durée initiale : {silence.duration_ticks} ticks (strictement positive, A.19)")
    rejet(
        "durée initiale nulle",
        lambda: transcript.add_silence(0),
    )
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

    section(6, "Les répliques : copies locales denses, filtrage moteur (I.1, III.6, A.23, A.24)")
    # Le présent a commité les événements 0 à 3 et 20 ticks du silence
    # (présent (4, 20), §5) : le moteur diffuse ce préfixe commité aux
    # répliques humaines — append-only, jamais de troncature (A.23). La
    # diffusion tick par tick est un effet interne du transcript (A.23) :
    # la réplique est mise à jour par les opérations du cœur, et la
    # présentation la rend entièrement (A.24). L'état au début de ces
    # événements est l'état initial : l'annotation du silence (main de
    # David, §4) n'a pas d'effet sur les snapshots des événements.
    for replica in replicas.values():
        replica.add_locution("charlie", "  J'aime les chatons  ", state=INITIAL_STATE)
        replica.add_locution("david", "Le code est 1234", state=INITIAL_STATE)
        replica.add_locution("charlie", "Il va", state=INITIAL_STATE)
        replica.extend_locution(" partir")
        replica.add_locution("benjamin", "J'ai", state=INITIAL_STATE)
        replica.extend_locution(" 1234")
        replica.add_silence(20, state=INITIAL_STATE)  # la part commitée du silence
    for participant_id in ("alice", "benjamin", "charlie", "david"):
        replica = replicas[participant_id]
        print(
            f"  {participant_id} : {len(replica)} événements portés — "
            f"slots : {[e is not None for e in replica.events]}"
        )
    # L'annotation du silence (main de David, posée au tick 20, §4) n'est
    # pas encore commitée : le présent est au tick 20, le tick 20 n'est pas
    # diffusé — les répliques ne la reçoivent pas encore (A.23).
    print("  rendu de la réplique de David :")
    print(f"    {render_view(replicas['david'], 'david')}")

    section(7, "Présentation : rendu complet des répliques (I.1, I.2, A.5, A.24)")
    # Les répliques humaines ne reçoivent que du contenu commité
    # (III.6, A.23) : le présent partagé commit le silence entier — le
    # tick 20, où est posée l'annotation (main de David, §4), est diffusé :
    # la réplique reçoit d'abord le prolongement du silence d'un tick,
    # puis l'annotation (filtrée par visibilité : David et le MJ), puis le
    # reste du silence.
    transcript.commit_to(Marker(event_index=4, tick=transcript.event(4).duration_ticks))
    for replica in replicas.values():
        replica.extend_silence(1)  # le tick 20 (l'annotation)
    for replica in (replicas["david"], replicas["alice"]):
        replica.add_annotation(
            AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
        )
    for replica in replicas.values():
        replica.extend_silence(20)  # 21 -> 41
    # Charlie continue de parler (production incrémentale, A.17) ; au
    # dernier tick, Benjamin demande un aparté secret au MJ (scénario I.2) —
    # l'annotation n'est visible que de Benjamin et d'Alice. Le présent
    # commit la locution entière : le moteur la diffuse ensuite aux
    # répliques (append-only), dans l'ordre du moteur (ajout, annotation,
    # extension — la position de l'annotation est celle du dernier tick de
    # la base, avant l'extension).
    etat = transcript.state  # main de David levée (§4, commitée)
    transcript.add_locution("charlie", "J'accepte qu'on me bande les yeux")
    transcript.add_annotation(
        AnnotationType.ASIDE_REQUEST,
        "benjamin",
        frozenset({"benjamin", "alice"}),
    )
    transcript.extend_locution(" mais pas qu'on me lie les mains.")
    transcript.commit_to(Marker(event_index=5, tick=len(transcript.event(5).ticks)))
    for replica in replicas.values():
        replica.add_locution("charlie", "J'accepte qu'on me bande les yeux", state=etat)
    for replica in (replicas["benjamin"], replicas["alice"]):
        replica.add_annotation(
            AnnotationType.ASIDE_REQUEST, "benjamin", frozenset({"benjamin", "alice"})
        )
    for replica in replicas.values():
        replica.extend_locution(" mais pas qu'on me lie les mains.")
    # La réplique est totalement rendable (A.24) : la présentation la rend
    # en entier — le contexte d'un participant LLM serait le même rendu de
    # sa réplique (A.14 : plus de « contexte construit par le moteur »).
    print("rendu de la réplique de chaque participant sur la scène complète :")
    for participant_id in ("alice", "benjamin", "charlie", "david"):
        print(f"  {participant_id} :")
        print(f"    {render_view(replicas[participant_id], participant_id)}")

    section(8, "Interruption et jet de la spéculation (I.4, III.3, A.17)")
    # Le présent atteint la fin de la locution 5 ; Charlie commence une
    # nouvelle locution, et le moteur anticipe la suite en supposant que les
    # humains restent silencieux (III.3).
    transcript.commit_to(Marker(event_index=5, tick=len(transcript.event(5).ticks)))
    transcript.add_locution("charlie", "Et si on partait à la plage")
    # L'annotation se place structurellement sur le dernier tick de la
    # locution (A.17) — au-delà de la zone qui sera diffusée : elle sera
    # jetée par la coupure. C'est David qui baisse la main : il l'avait
    # levée au §4 (I.7, A.22 — on ne baisse qu'une main levée).
    transcript.add_annotation(
        AnnotationType.HAND_LOWER,
        "david",
        transcript.all_participant_ids,
    )
    transcript.add_locution("benjamin", "Bonne idée.")  # spéculation (III.3)
    afficher(transcript, "spéculation en file")
    # Le présent avance dans la locution de Charlie (2 ticks : « Et s »)...
    transcript.commit_to(Marker(event_index=6, tick=2))
    # ...et David coupe la parole : delete_after tronque la locution au
    # présent et jette la spéculation — l'opération unique qui unifie I.4
    # (interruption) et III.3 (jet du travail anticipé).
    rejet(
        "supprimer du contenu commité",
        lambda: transcript.delete_after(Marker(event_index=3, tick=1)),
    )
    transcript.delete_after(Marker(event_index=6, tick=2))
    # Les répliques humaines n'ont jamais reçu la spéculation (contenu
    # commité seulement) : le marqueur du moteur est au-delà de leur queue —
    # la troncature est un no-op (A.24), jamais une troncature subie
    # (A.23 : append-only). Les répliques LLM, elles, reçoivent
    # `truncate(marqueur)` (A.23, demo_speculation).
    for replica in replicas.values():
        replica.delete_after(Marker(event_index=6, tick=2))  # no-op
    afficher(transcript, "après l'interruption")
    # La coupure a jeté la spéculation : la part commitée de la locution
    # tronquée est diffusée aux répliques qui ne la portaient pas — append
    # en queue, texte tronqué comme base (A.24). Le snapshot de l'événement
    # tronqué : le baisser de main est jeté avec la coupure, l'état est
    # replié — la main de David est de nouveau levée (A.22).
    tronquee = transcript.event(6)
    print(
        f"locution tronquée : « {tronquee.text} »",
        f"(annotations : {tronquee.annotations} — celle du dernier tick est jetée)",
    )
    for replica in replicas.values():
        replica.add_locution("charlie", tronquee.text, state=tronquee.state)
    # David prend la parole : le moteur commit la locution et la diffuse aux
    # répliques (append-only), qui portent alors la même séquence dense que
    # le transcript moteur — la position est l'index du transcript (A.24).
    etat = transcript.state
    transcript.add_locution("david", "Attendez, j'ai une idée.")
    transcript.commit_to(Marker(event_index=7, tick=len(transcript.event(7).ticks)))
    for replica in replicas.values():
        replica.add_locution("david", "Attendez, j'ai une idée.", state=etat)
    for participant_id in ("alice", "benjamin", "charlie", "david"):
        replica = replicas[participant_id]
        print(
            f"  {participant_id} : {len(replica)} événements portés — "
            f"slots : {[e is not None for e in replica.events]}"
        )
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

    section(10, "L'état du jeu porté par les événements (I.7, I.8, I.9, A.22)")
    # Chaque événement porte l'état du jeu à son début (A.22) : mains
    # levées, demandes d'aparté en attente, aparté en cours, accès aux
    # documents. C'est la mémoïsation de la déduction de l'I.7, prouvablement
    # égale — le transcript valide donc chaque action contre l'état courant
    # (transcript.state) ; l'arbitrage concurrent reste au moteur (I.6).
    jeu = Transcript(participants)
    jeu.add_locution("charlie", "Bonsoir tout le monde.")
    jeu.add_annotation(
        AnnotationType.HAND_RAISE, "david", frozenset({"david", "alice"})
    )
    jeu.add_silence(3)
    jeu.add_annotation(
        AnnotationType.ASIDE_REQUEST, "benjamin", frozenset({"benjamin", "alice"})
    )
    print("snapshots (état au début de l'événement) :")
    for index, event in enumerate(jeu.events):
        print(f"  [{index}] {afficher_etat(jeu, event.state)}")
    print(f"  état courant : {afficher_etat(jeu, jeu.state)}")
    # Les actions à visibilité restreinte mettent à jour l'état quand même :
    # l'état est l'état du monde ; le filtrage de visibilité se fait à la
    # consommation (présentation, prompt — A.22).
    rejet(
        "main déjà levée (I.7)",
        lambda: jeu.add_annotation(
            AnnotationType.HAND_RAISE, "david", jeu.all_participant_ids
        ),
    )
    rejet(
        "baisser une main baissée (I.7)",
        lambda: jeu.add_annotation(
            AnnotationType.HAND_LOWER, "benjamin", jeu.all_participant_ids
        ),
    )
    jeu.add_annotation(
        AnnotationType.HAND_LOWER, "david", jeu.all_participant_ids
    )
    # Les demandes d'aparté sont réservées aux joueurs (I.7) ; les apartés
    # sont déclenchés par le MJ qui en fait partie, non imbriqués (I.8).
    rejet(
        "demande d'aparté du MJ (I.7)",
        lambda: jeu.add_annotation(
            AnnotationType.ASIDE_REQUEST, "alice", frozenset({"alice"})
        ),
    )
    rejet(
        "aparté sans le MJ (I.8)",
        lambda: jeu.add_event(
            EventType.ASIDE_START, payload={"participants": ["benjamin", "charlie"]}
        ),
    )
    jeu.add_event(
        EventType.ASIDE_START,
        visibility=frozenset({"alice", "benjamin"}),
        payload={"participants": ["alice", "benjamin"]},
    )
    print(f"  après le déclenchement : {afficher_etat(jeu, jeu.state)}")
    rejet(
        "aparté imbriqué (I.8)",
        lambda: jeu.add_event(
            EventType.ASIDE_START, payload={"participants": ["alice", "charlie"]}
        ),
    )
    rejet(
        "retrait du MJ de son aparté (I.8)",
        lambda: jeu.add_event(
            EventType.ASIDE_REMOVE_PARTICIPANT, payload={"participant": "alice"}
        ),
    )
    jeu.add_event(
        EventType.ASIDE_ADD_PARTICIPANT,
        visibility=frozenset({"alice", "benjamin"}),
        payload={"participant": "charlie"},
    )
    jeu.add_event(
        EventType.ASIDE_END, visibility=frozenset({"alice", "benjamin", "charlie"})
    )
    rejet(
        "fin d'aparté sans aparté (I.8)",
        lambda: jeu.add_event(EventType.ASIDE_END),
    )
    # Les accès aux documents (I.9) : pas d'octroi en double, pas de
    # révocation sans accès.
    jeu.add_document(Document(id="lettre", content="Une lettre."))
    jeu.add_locution("alice", "Voici la lettre.")
    jeu.add_annotation(
        AnnotationType.DOCUMENT_GRANT,
        "alice",
        jeu.all_participant_ids,
        payload={"document_id": "lettre", "participants": ["benjamin"]},
    )
    print(f"  après l'octroi : {afficher_etat(jeu, jeu.state)}")
    rejet(
        "octroi de document en double (I.9)",
        lambda: jeu.add_annotation(
            AnnotationType.DOCUMENT_GRANT,
            "alice",
            jeu.all_participant_ids,
            payload={"document_id": "lettre", "participants": ["benjamin"]},
        ),
    )
    jeu.add_annotation(
        AnnotationType.DOCUMENT_REVOKE,
        "alice",
        jeu.all_participant_ids,
        payload={"document_id": "lettre", "participants": ["benjamin"]},
    )
    rejet(
        "révocation sans accès (I.9)",
        lambda: jeu.add_annotation(
            AnnotationType.DOCUMENT_REVOKE,
            "alice",
            jeu.all_participant_ids,
            payload={"document_id": "lettre", "participants": ["benjamin"]},
        ),
    )
    # Rollback : la coupure (I.4, III.3) rejette l'effet de l'action
    # supprimée — la main redevient levable (A.22).
    coupure = Transcript(participants)
    coupure.add_locution("charlie", "J'aime les chatons")
    coupure.add_annotation(
        AnnotationType.HAND_RAISE, "david", coupure.all_participant_ids
    )
    print(f"  avant coupure : {afficher_etat(coupure, coupure.state)}")
    coupure.delete_after(Marker(event_index=0, tick=1))
    print(f"  après coupure : {afficher_etat(coupure, coupure.state)}")
    coupure.add_annotation(
        AnnotationType.HAND_RAISE, "david", coupure.all_participant_ids
    )
    print(f"  re-lever accepté : {afficher_etat(coupure, coupure.state)}")
    print()
    print("Fin de la démo. Le moteur (phase 2) pilotera ces opérations :")
    print("production incrémentale, commit du présent, interruptions, répliques.")


if __name__ == "__main__":
    main()
