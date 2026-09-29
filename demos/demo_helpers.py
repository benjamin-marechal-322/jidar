import sys

from jidar.transcript import EventType, GameState, Transcript, display_name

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
