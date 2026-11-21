"""Démo du module transcript (phase 1).

Une table de jeu : Alice (MJ) et Benjamin, Charlie, Denis (joueurs).
Chaque section illustre un mécanisme du transcript, avec sa référence dans
la spécification (doc/specification.md) ou la conception
(doc/conception.md). L'exécution est déterministe : pas de LLM, pas de
réseau.

Exécution : uv run python demos/demo_transcript.py
"""

import textwrap
from collections.abc import Callable, Sequence

from demo_helpers import canonical_content, extension_content, section, show, show_state

from jidar.transcript import (
    SILENCE_TICK_DURATION,
    AnnotationType,
    Document,
    EndCause,
    EventType,
    FakeNumberConverter,
    Marker,
    PacingPolicy,
    Participant,
    ParticipantRole,
    Transcript,
    TranscriptCore,
    UniformPacing,
    render_view,
)


def expect_rejection(label: str, action: Callable[[], None]) -> None:
    """Déclenche une opération censée être refusée par le modèle et affiche
    le rejet. Les invariants du transcript sont des ValueError."""
    try:
        action()
    except ValueError as error:
        print(f"  [rejeté] {label}")
        print(f"      -> {error}")
        return
    raise AssertionError(f"invariant non respecté : {label}")


def open_locution(replica: TranscriptCore, speaker: str, text: str, cuts) -> None:
    """Ce que le moteur transmet à une réplique pour une locution : son
    ouverture, puis son texte en contenu canonique (conception 3.2)."""
    replica.add_locution(speaker)
    replica.extend_locution(text, cuts)


def speak(transcript: Transcript, speaker: str, raw_text: str):
    """Une locution de `speaker`, après ce que contient le transcript : la fin
    dit ce qui suit (spec I.2, conception 2.4) — une locution ou un silence
    en cours est d'abord terminé par la prise de parole de `speaker` ; s'il
    parlait déjà, il termine sa locution et reprend la parole après un
    silence de 0 s."""
    last = transcript.event(len(transcript) - 1) if len(transcript) else None
    if last is not None and last.type is EventType.LOCUTION and last.speaker == speaker:
        pause(transcript, 0)
    _close(transcript, EndCause.TAKE_FLOOR, speaker)
    return transcript.add_locution(speaker, raw_text)


def pause(transcript: Transcript, ticks: int):
    """Un silence après ce que contient le transcript : une locution en cours
    est d'abord terminée par son locuteur."""
    last = transcript.event(len(transcript) - 1) if len(transcript) else None
    if last is not None and last.type is EventType.LOCUTION:
        _close(transcript, EndCause.STOP_SPEAKING, last.speaker)
    return transcript.add_silence(ticks)


def pilot(transcript: Transcript, type: EventType, payload: dict | None = None):
    """Un événement d'aparté piloté par le MJ, après ce que contient le
    transcript : un aparté se termine par un silence, ici de 0 s, et
    l'événement en cours reçoit la fin d'aparté du MJ. Refusé, l'événement
    garde sa fin d'avant."""
    if transcript.event(len(transcript) - 1).type not in (EventType.LOCUTION, EventType.SILENCE):
        transcript.add_silence(0)
    closed = _close(transcript, EndCause(_ASIDE_CAUSE[type]), transcript.game_master().id)
    try:
        return transcript.add_event(type, payload=payload)
    except ValueError:
        if closed:
            transcript.remove_end()
        raise


_ASIDE_CAUSE = {
    EventType.ASIDE_START: "aside_start",
    EventType.ASIDE_ADD_PARTICIPANT: "aside_add",
    EventType.ASIDE_REMOVE_PARTICIPANT: "aside_remove",
    EventType.ASIDE_END: "aside_end",
}


def _close(transcript: Transcript, cause: EndCause, author: str) -> bool:
    if not len(transcript):
        return False
    last = transcript.event(len(transcript) - 1)
    if last.end is not None:
        return False
    transcript.end_event(cause, author)
    return True


def silence_ticks(duration_s: float) -> int:
    """Nombre de ticks pour une durée de silence (ex. 0,5 s -> 5 ticks)."""
    return round(duration_s / SILENCE_TICK_DURATION)


def elapsed_seconds(ticks: Sequence[str], policy: PacingPolicy) -> float:
    """Durée totale des ticks d'une locution selon la politique : le temps est
    dérivé des ticks, sans horloge ; le tick d'ouverture ne dure rien."""
    return round(sum(policy.tick_duration(i, ticks) for i in range(1, len(ticks))), 9)


def main() -> None:
    section(1, "Mise en place : participants et transcript (I.2)")
    participants = [
        Participant(id="alice", name="Alice", role=ParticipantRole.GAME_MASTER),
        Participant(id="benjamin", name="Benjamin", role=ParticipantRole.PLAYER),
        Participant(id="charlie", name="Charlie", role=ParticipantRole.PLAYER),
        Participant(id="denis", name="Denis", role=ParticipantRole.PLAYER),
    ]
    # Le transcript exige exactement un MJ et des identifiants uniques.
    without_game_master = [p for p in participants if p.id != "alice"]
    two_game_masters = [
        participants[0],
        Participant(id="erika", name="Érika", role=ParticipantRole.GAME_MASTER),
        *participants[1:],
    ]
    expect_rejection("aucun MJ", lambda: Transcript(without_game_master))
    expect_rejection("deux MJ", lambda: Transcript(two_game_masters))
    expect_rejection(
        "identifiants en double",
        lambda: Transcript([participants[0], participants[1], participants[1]]),
    )
    # Le convertisseur de nombres est pluggable (I.3) ; l'implémentation
    # factice lit les chiffres un à un — l'implémentation LLM contextuelle
    # est prévue en phase 3 (`doc/plan.md`).
    converter = FakeNumberConverter()
    transcript = Transcript(participants, number_converter=converter)
    print(f"participants : {', '.join(p.name for p in transcript.participants.values())}")
    print(f"MJ : {transcript.game_master().name}")
    show(transcript, "transcript initial")
    # Les répliques des participants (I.1, III.6, conception 3, 2.7) : une
    # instance du cœur du transcript par participant — un slot par
    # événement du transcript (la position est l'index du transcript),
    # aucun présent, aucune logique de visibilité. Le moteur est l'unique
    # écrivain : il filtre avant d'appeler les participants (événement
    # porté → opération d'ajout, événement non porté → `skip_event`) et ne
    # diffuse aux humains que le contenu commité (append-only, jamais de
    # troncature). Les sections suivantes jouent ce rôle du moteur.
    replicas = {p.id: TranscriptCore(participants) for p in participants}

    section(2, "Locution : normalisation, points de coupure, ticks (I.2, conception 2.2)")
    event = speak(transcript, "charlie", "  J'aime les chatons  ")
    # Normalisation (conception 2.3) : espaces multiples supprimés ; le texte est coupé
    # en ticks selon la famille complète — un tick par son voyelle atteint.
    print(f"texte normalisé : « {event.text} »")
    print(f"ticks : {event.ticks}")
    print(f"bornes des ticks fermés : {event.cuts} (dernière = fin du texte, conception 2.1)")
    print(f"durée portée par l'événement : {event.duration_ticks} ticks (stockée, conception 2.1)")
    # Un nombre est converti avant le découpage (I.3) : c'est le texte parlé
    # (celui du convertisseur) qui est coupé.
    code = speak(transcript, "denis", "Le code est 1234")
    print(f"« Le code est 1234 » -> « {code.text} » -> {code.ticks}")
    # Le tick absolu est stocké sur l'événement à l'insertion (somme des
    # durées précédentes, conception 2.1).
    print(f"tick absolu de l'événement 1 : {transcript.absolute_tick(1)}")
    # Le présent est toujours à (-1, 0) : les locutions sont spéculatives —
    # les répliques humaines ne reçoivent que le contenu commité (conception 3) :
    # rien à diffuser pour l'instant.
    show(transcript, "après les deux locutions")

    section(3, "Production incrémentale des locutions (conception 2.4)")
    # Le moteur diffuse une locution produite en chunks : l'événement existe
    # avant d'être complet et se prolonge par extend_locution. Contrat de
    # frontière de mot (conception 2.4) : un chunk commence par un espace — le moteur
    # tamponne le mot incomplet avant de l'émettre.
    loc = speak(transcript, "charlie", "Il va")
    first_chunk_ticks = loc.ticks
    transcript.extend_locution(" partir")
    print(f"après extension : « {loc.text} » -> {loc.ticks}")
    stable = loc.ticks[: len(first_chunk_ticks)] == first_chunk_ticks
    print(f"coupures stables des mots terminés : {stable} (conception 2.4)")
    # Rien n'est re-normalisé : le chunk seul est normalisé, le convertisseur
    # de nombres reçoit le texte précédent comme contexte.
    number = speak(transcript, "benjamin", "J'ai")
    transcript.extend_locution(" 1234")
    print(f"après extension : « {number.text} » (numéro entier dans le chunk)")
    # Un chunk sans espace de tête n'est pas une extension : le mot est coupé
    # à mi-mot — c'est la fin de la locution, pas une couture (conception 2.4).
    contract = Transcript(participants)
    speak(contract, "denis", "J'ai 12")
    expect_rejection("chunk sans espace de tête", lambda: contract.extend_locution("34"))
    show(transcript, "après production incrémentale")

    section(4, "Silences : durée initiale et accumulée, invariants (conception 2.4, 2.1)")
    # conception 2.1 : un silence commence par son tick d'ouverture, sans
    # durée, suivi de ses ticks de silence — il peut n'en avoir aucun (0 s).
    silence = pause(transcript, 20)
    print(f"durée initiale : {silence.duration_ticks} ticks, ouverture comprise (conception 2.1)")
    expect_rejection(
        "nombre de ticks négatif",
        lambda: Transcript(participants).add_silence(-1),
    )
    # L'annotation se place structurellement sur le dernier tick de
    # l'événement (position dérivée, conception 2.4) : le moteur a d'abord supprimé le
    # contenu qui suit le tick d'insertion (delete_after).
    transcript.add_annotation(AnnotationType.HAND_RAISE, "denis")
    print("Denis lève la main après 2,0 s de silence (visible de tous)")
    transcript.extend_silence(20)  # 41 ticks, ouverture comprise = 4,0 s
    print(f"durée accumulée : {transcript.event(4).duration_ticks} ticks (4,0 s)")
    show(transcript, "après le silence")

    section(5, "Le présent partagé et le commit (spec I.3, conception 2.7)")
    # Le présent avance par commit_to : tout ce qui précède devient le passé
    # immuable — c'est ce préfixe commité que l'append-only protège (III.6).
    transcript.commit_to(Marker(event_index=1, boundary=1))
    present = transcript.present
    print(
        f"présent : ({present.event_index}, {present.boundary}) — passé commité :",
        "événement 0 entier + le tick d'ouverture de l'événement 1",
    )
    expect_rejection(
        "faire reculer le présent",
        lambda: transcript.commit_to(Marker(event_index=0, boundary=4)),
    )
    # Discipline de pile (conception 2.4) : l'API ne porte que sur le dernier
    # événement — pour intervenir sur une locution dépassée, le moteur
    # supprime d'abord le contenu qui suit (delete_after).
    expect_rejection(
        "prolonger une locution quand le dernier événement est un silence",
        lambda: transcript.extend_locution(" encore"),
    )
    # Frontière de production (conception 2.4) : à la frontière exacte (présent == fin
    # de l'événement), l'événement reste extensible — le moteur a diffusé
    # jusqu'à la fin du contenu généré et la génération continue (III.1).
    frontier = Transcript(participants)
    frontier_locution = speak(frontier, "charlie", "Bonjour.")
    frontier.commit_to(Marker(event_index=0, boundary=len(frontier_locution.ticks)))
    frontier.extend_locution(" tout le monde")
    print(f"extension à la frontière : « {frontier.event(0).text} »")
    # Le présent traverse le silence : le marqueur est borné par la durée
    # accumulée.
    expect_rejection(
        "marqueur au-delà de la durée du silence",
        lambda: transcript.commit_to(Marker(event_index=4, boundary=99)),
    )
    transcript.commit_to(Marker(event_index=4, boundary=20))
    present = transcript.present
    print(
        f"présent dans le silence : ({present.event_index}, {present.boundary})",
        "— 1,9 s écoulées sur 4,0 s",
    )
    show(transcript, "présent à l'intérieur du silence")

    section(6, "Les répliques : copies locales denses, filtrage moteur (conception 2.7, 3.2)")
    # Le présent a commité les événements 0 à 3 et le début du silence
    # (présent (4, 20), §5) : le moteur diffuse ce préfixe commité aux
    # répliques humaines — append-only, jamais de troncature (conception 3). La
    # diffusion tick par tick est un effet interne du transcript (conception 3) :
    # la réplique est mise à jour par les opérations du cœur, et la
    # présentation la rend entièrement (conception 2.7). L'état au début de ces
    # événements est l'état initial, dérivé par la réplique (conception 2.6) :
    # l'annotation du silence (main de Denis, §4) n'a pas d'effet sur les
    # snapshots des événements.
    for replica in replicas.values():
        open_locution(replica, "charlie", *canonical_content("  J'aime les chatons  ", converter))
        open_locution(replica, "denis", *canonical_content("Le code est 1234", converter))
        open_locution(replica, "charlie", *canonical_content("Il va", converter))
        replica.extend_locution(*extension_content(" partir", "Il va", converter))
        open_locution(replica, "benjamin", *canonical_content("J'ai", converter))
        replica.extend_locution(*extension_content(" 1234", "J'ai", converter))
        replica.add_silence(19)  # la part commitée : ouverture et 19 ticks
    for participant_id in ("alice", "benjamin", "charlie", "denis"):
        replica = replicas[participant_id]
        print(
            f"  {participant_id} : {len(replica)} événements portés — "
            f"slots : {[e.type is not EventType.SKIP for e in replica.events]}"
        )
    # L'annotation du silence (main de Denis, qui ferme le tick 20, §4)
    # n'est pas encore commitée : le présent est à la frontière 20, le tick
    # 20 n'est pas diffusé — les répliques ne la reçoivent pas encore
    # (conception 3).
    print("  rendu de la réplique de Denis :")
    print(textwrap.indent(render_view(replicas["denis"], "denis"), "    "))

    section(7, "Présentation : rendu complet des répliques (I.1, I.2, conception 2.9, 2.7)")
    # Les répliques humaines ne reçoivent que du contenu commité
    # (III.6, conception 3) : le présent partagé commit le silence entier — le
    # tick 20, où est posée l'annotation (main de Denis, §4), est diffusé :
    # la réplique reçoit d'abord le prolongement du silence d'un tick,
    # puis l'annotation (visible de tous, comme le silence qui la porte),
    # puis le reste du silence.
    transcript.commit_to(Marker(event_index=4, boundary=transcript.event(4).duration_ticks))
    for replica in replicas.values():
        replica.extend_silence(1)  # le tick 20 (l'annotation)
    for replica in replicas.values():
        replica.add_annotation(AnnotationType.HAND_RAISE, "denis", transcript.all_participant_ids)
    for replica in replicas.values():
        replica.extend_silence(20)  # 21 -> 41
    # Charlie continue de parler (production incrémentale, conception 2.4) ; au
    # dernier tick, Benjamin demande un aparté secret au MJ (scénario I.2) —
    # l'annotation n'est visible que de Benjamin et d'Alice. Le présent
    # commit la locution entière : le moteur la diffuse ensuite aux
    # répliques (append-only), dans l'ordre du moteur (ajout, annotation,
    # extension — la position de l'annotation est celle du dernier tick de
    # la base, avant l'extension). Le snapshot de la locution — la main de
    # Denis levée (§4, commitée) — est dérivé par chaque réplique (conception 2.6).
    speak(transcript, "charlie", "J'accepte qu'on me bande les yeux")
    transcript.add_annotation(AnnotationType.ASIDE_REQUEST, "benjamin")
    transcript.extend_locution(" mais pas qu'on me lie les mains.")
    transcript.commit_to(Marker(event_index=5, boundary=len(transcript.event(5).ticks)))
    for replica in replicas.values():
        open_locution(
            replica, "charlie", *canonical_content("J'accepte qu'on me bande les yeux", converter)
        )
    for replica in (replicas["benjamin"], replicas["alice"]):
        replica.add_annotation(
            AnnotationType.ASIDE_REQUEST, "benjamin", frozenset({"benjamin", "alice"})
        )
    for replica in replicas.values():
        replica.extend_locution(
            *extension_content(
                " mais pas qu'on me lie les mains.",
                "J'accepte qu'on me bande les yeux",
                converter,
            )
        )
    # La réplique est totalement rendable (conception 2.7) : la présentation la rend
    # en entier — le contexte d'un participant LLM serait le même rendu de
    # sa réplique (conception 2.4 : plus de « contexte construit par le moteur »).
    print("rendu de la réplique de chaque participant sur la scène complète :")
    for participant_id in ("alice", "benjamin", "charlie", "denis"):
        print(f"  {participant_id} :")
        print(textwrap.indent(render_view(replicas[participant_id], participant_id), "    "))

    section(8, "Interruption et jet de la spéculation (I.4, III.3, conception 2.4)")
    # Le présent atteint la fin de la locution 5 ; Alice prend la parole, et
    # le moteur anticipe la suite en supposant que les
    # humains restent silencieux (III.3).
    transcript.commit_to(Marker(event_index=5, boundary=len(transcript.event(5).ticks)))
    speak(transcript, "alice", "Et si on partait à la plage")
    # L'annotation se place structurellement sur le dernier tick de la
    # locution (conception 2.4) — au-delà de la zone qui sera diffusée : elle sera
    # jetée par la coupure. C'est Denis qui baisse la main : il l'avait
    # levée au §4 (I.7, conception 2.6 — on ne baisse qu'une main levée).
    transcript.add_annotation(AnnotationType.HAND_LOWER, "denis")
    speak(transcript, "benjamin", "Bonne idée.")  # spéculation (III.3)
    show(transcript, "spéculation en file")
    # Le présent avance dans la locution d'Alice (l'ouverture et 2 ticks)...
    transcript.commit_to(Marker(event_index=6, boundary=3))
    # ...et Denis coupe la parole : delete_after tronque la locution au
    # présent et jette la spéculation — l'opération unique qui unifie I.4
    # (interruption) et III.3 (jet du travail anticipé).
    expect_rejection(
        "supprimer du contenu commité",
        lambda: transcript.delete_after(Marker(event_index=3, boundary=1)),
    )
    transcript.delete_after(Marker(event_index=6, boundary=3))
    # Les répliques humaines n'ont jamais reçu la spéculation (contenu
    # commité seulement) : le marqueur du moteur est au-delà de leur queue —
    # la troncature est un no-op (conception 2.7), jamais une troncature subie
    # (conception 3 : append-only). Les répliques LLM, elles, reçoivent
    # `truncate(marqueur)` (conception 3, demo_speculation).
    for replica in replicas.values():
        replica.delete_after(Marker(event_index=6, boundary=3))  # no-op
    show(transcript, "après l'interruption")
    # La coupure a jeté la spéculation : la part commitée de la locution
    # tronquée est diffusée aux répliques qui ne la portaient pas — append
    # en queue, texte tronqué comme base (conception 2.7). Le baisser de main est jeté
    # avec la coupure : l'état de chaque réplique est replié — la main de
    # Denis est de nouveau levée (conception 2.6).
    truncated = transcript.event(6)
    print(
        f"locution tronquée : « {truncated.text} »",
        f"(annotations : {truncated.annotations} — celle du dernier tick est jetée)",
    )
    for replica in replicas.values():
        open_locution(replica, "alice", truncated.text, truncated.cuts[1:])
    # Denis prend la parole : le moteur commit la locution et la diffuse aux
    # répliques (append-only), qui portent alors la même séquence dense que
    # le transcript moteur — la position est l'index du transcript (conception 2.7).
    speak(transcript, "denis", "Attendez, j'ai une idée.")
    transcript.commit_to(Marker(event_index=7, boundary=len(transcript.event(7).ticks)))
    for replica in replicas.values():
        open_locution(replica, "denis", *canonical_content("Attendez, j'ai une idée.", converter))
    for participant_id in ("alice", "benjamin", "charlie", "denis"):
        replica = replicas[participant_id]
        print(
            f"  {participant_id} : {len(replica)} événements portés — "
            f"slots : {[e.type is not EventType.SKIP for e in replica.events]}"
        )
    show(transcript, "après la prise de parole de Denis")

    section(9, "Pacing : durées dérivées des ticks (I.3, conception 2.8)")
    ticks = transcript.event(0).ticks
    print(f"ticks de l'événement 0 : {ticks}")
    # Politique par défaut : 0,1 s par tick (uniforme).
    print(f"UniformPacing : {elapsed_seconds(ticks, UniformPacing())} s")

    class EndOfSentencePacing:
        # La politique reçoit l'index du tick et la liste complète des ticks
        # de la locution (conception 2.8) : elle peut allonger le tick final (fin de
        # phrase). Le silence ne passe pas par la politique (I.3).

        def tick_duration(self, tick_index: int, ticks: Sequence[str]) -> float:
            return 0.3 if tick_index == len(ticks) - 1 else 0.1

    print(f"FinDePhrase (tick final à 0,3 s) : {elapsed_seconds(ticks, EndOfSentencePacing())} s")
    print(f"silence : {SILENCE_TICK_DURATION} s/tick — 0,5 s = {silence_ticks(0.5)} ticks")

    section(10, "L'état du jeu porté par les événements (I.7, I.8, I.9, conception 2.6)")
    # Chaque événement porte l'état du jeu à son début (conception 2.6) : mains
    # levées, demandes d'aparté en attente, aparté en cours, accès aux
    # documents. C'est la mémoïsation de la déduction de l'I.7, prouvablement
    # égale — le transcript valide donc chaque action contre l'état courant
    # (transcript.state) ; l'arbitrage concurrent reste au moteur (I.6).
    game = Transcript(participants)
    speak(game, "charlie", "Bonsoir tout le monde.")
    game.add_annotation(AnnotationType.HAND_RAISE, "denis")
    pause(game, 3)
    game.add_annotation(AnnotationType.ASIDE_REQUEST, "benjamin")
    print("snapshots (état au début de l'événement) :")
    for index, event in enumerate(game.events):
        print(f"  [{index}] {show_state(game, event.state)}")
    print(f"  état courant : {show_state(game, game.state)}")
    # Les actions à visibilité restreinte mettent à jour l'état quand même :
    # l'état est l'état du monde ; le filtrage de visibilité se fait à la
    # consommation (présentation, prompt — conception 2.6).
    expect_rejection(
        "main déjà levée (I.7)",
        lambda: game.add_annotation(AnnotationType.HAND_RAISE, "denis"),
    )
    expect_rejection(
        "baisser une main baissée (I.7)",
        lambda: game.add_annotation(AnnotationType.HAND_LOWER, "benjamin"),
    )
    game.add_annotation(AnnotationType.HAND_LOWER, "denis")
    # Les demandes d'aparté sont réservées aux joueurs (I.7) ; les apartés
    # sont déclenchés par le MJ qui en fait partie, non imbriqués (I.8).
    expect_rejection(
        "demande d'aparté du MJ (I.7)",
        lambda: game.add_annotation(AnnotationType.ASIDE_REQUEST, "alice"),
    )
    expect_rejection(
        "aparté sans le MJ (I.8)",
        lambda: pilot(
            game, EventType.ASIDE_START, payload={"participants": ["benjamin", "charlie"]}
        ),
    )
    pilot(game, EventType.ASIDE_START, payload={"participants": ["alice", "benjamin"]})
    print(f"  après le déclenchement : {show_state(game, game.state)}")
    expect_rejection(
        "aparté imbriqué (I.8)",
        lambda: pilot(game, EventType.ASIDE_START, payload={"participants": ["alice", "charlie"]}),
    )
    expect_rejection(
        "retrait du MJ de son aparté (I.8)",
        lambda: pilot(game, EventType.ASIDE_REMOVE_PARTICIPANT, payload={"participant": "alice"}),
    )
    pilot(game, EventType.ASIDE_ADD_PARTICIPANT, payload={"participant": "charlie"})
    pilot(game, EventType.ASIDE_END)
    expect_rejection(
        "fin d'aparté sans aparté (I.8)",
        lambda: pilot(game, EventType.ASIDE_END),
    )
    # Les accès aux documents (I.9) : pas d'octroi en double, pas de
    # révocation sans accès.
    game.add_document(Document(id="lettre", content="Une lettre."))
    speak(game, "alice", "Voici la lettre.")
    game.add_annotation(
        AnnotationType.DOCUMENT_GRANT,
        "alice",
        payload={"document_id": "lettre", "participants": ["benjamin"]},
    )
    print(f"  après l'octroi : {show_state(game, game.state)}")
    expect_rejection(
        "octroi de document en double (I.9)",
        lambda: game.add_annotation(
            AnnotationType.DOCUMENT_GRANT,
            "alice",
            payload={"document_id": "lettre", "participants": ["benjamin"]},
        ),
    )
    game.add_annotation(
        AnnotationType.DOCUMENT_REVOKE,
        "alice",
        payload={"document_id": "lettre", "participants": ["benjamin"]},
    )
    expect_rejection(
        "révocation sans accès (I.9)",
        lambda: game.add_annotation(
            AnnotationType.DOCUMENT_REVOKE,
            "alice",
            payload={"document_id": "lettre", "participants": ["benjamin"]},
        ),
    )
    # Rollback : la coupure (I.4, III.3) rejette l'effet de l'action
    # supprimée — la main redevient levable (conception 2.6).
    cut = Transcript(participants)
    speak(cut, "charlie", "J'aime les chatons")
    cut.add_annotation(AnnotationType.HAND_RAISE, "denis")
    print(f"  avant coupure : {show_state(cut, cut.state)}")
    cut.delete_after(Marker(event_index=0, boundary=1))
    print(f"  après coupure : {show_state(cut, cut.state)}")
    cut.add_annotation(AnnotationType.HAND_RAISE, "denis")
    print(f"  re-lever accepté : {show_state(cut, cut.state)}")
    print()
    print("Fin de la démo. Le moteur pilote ces opérations (demo_exchange.py, demo_engine.py) :")
    print("production incrémentale, commit du présent, interruptions, répliques.")


if __name__ == "__main__":
    main()
