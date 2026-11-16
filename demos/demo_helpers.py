import sys

from jidar.transcript import (
    EventType,
    GameState,
    NumberConverter,
    Transcript,
    cut_points,
    display_name,
    normalize,
    normalize_chunk,
)

# Le terminal Windows peut être en page de code locale (cp1252) : on force
# UTF-8 pour l'affichage des accents et guillemets typographiques.
sys.stdout.reconfigure(encoding="utf-8")


def section(number: int, title: str) -> None:
    print()
    print("=" * 74)
    print(f"Section {number} — {title}")
    print("=" * 74)


def show(transcript: Transcript, title: str) -> None:
    """Affiche compactement l'état du transcript (événements + présent)."""
    print(f"  {title} :")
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
    absolute_tick = (
        0
        if present.event_index == -1
        else transcript.absolute_tick(present.event_index) + present.boundary
    )
    print(f"  présent : ({present.event_index}, {present.boundary}) — tick absolu {absolute_tick}")


def show_state(transcript: Transcript, state: GameState) -> str:
    """Affiche compactement l'état du monde (conception 2.6) : mains levées, demandes
    d'aparté en attente, aparté en cours, accès aux documents. L'état est
    l'état du monde — le filtrage de visibilité se fait à la consommation."""
    hands_raised = ", ".join(sorted(display_name(transcript, p) for p in state.hands_raised))
    aside_requests = ", ".join(sorted(display_name(transcript, p) for p in state.aside_requests))
    aside = ", ".join(sorted(display_name(transcript, p) for p in state.aside))
    documents = ", ".join(
        f"{doc} -> {display_name(transcript, p)}" for doc, p in sorted(state.documents)
    )
    return (
        f"mains : {hands_raised or '—'} | demandes : {aside_requests or '—'} "
        f"| aparté : {aside or 'aucun'} | documents : {documents or '—'}"
    )


def canonical_content(
    raw_text: str, converter: NumberConverter | None = None
) -> tuple[str, tuple[int, ...]]:
    """Le contenu canonique d'une locution (conception 2.4, 2.1, 2.7) : le texte
    normalisé et les bornes des ticks fermés — la forme que le transcript
    du moteur calcule sur le texte brut et que le cœur de la réplique reçoit
    (les démos jouent le moteur)."""
    text = normalize(raw_text, number_converter=converter)
    return text, tuple(c.position for c in cut_points(text)) + (len(text),)


def extension_content(
    raw_text: str,
    context: str,
    converter: NumberConverter | None = None,
) -> tuple[str, tuple[int, ...]]:
    """La partie canonique d'une extension (conception 2.4, 2.7) : la partie
    normalisée (espace de tête) et ses bornes de coupures — le chunk est
    normalisé avec le texte précédent comme contexte."""
    part = " " + normalize_chunk(raw_text, number_converter=converter, context=context)
    return part, tuple(c.position for c in cut_points(part)) + (len(part),)
