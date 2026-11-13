"""Scène de test sous forme de données (voir `scene.md`, dont elle reprend le texte et
les points de test).

Chaque point de test donne un transcript coupé au présent (liste de lignes, déjà au
format de présentation), une tâche et les participants interrogés. Pour `agir`, il
donne les instants à tester et les actions possibles de chaque participant.
"""

from dataclasses import dataclass, field

# Actions, identifiants internes -> numéro fixe (variantes « numeros » et « seule »).
FIXED_NUMBERS = {
    "rien": 1,
    "parole": 2,
    "lever_main": 3,
    "baisser_main": 4,
    "interrompre": 5,
    "penser": 6,
    "aparte": 7,
    "annuler_aparte": 8,
}

FIXED_LABELS = {
    "rien": "ne rien faire",
    "parole": "prendre la parole",
    "lever_main": "lever la main",
    "baisser_main": "baisser la main",
    "interrompre": "t'interrompre",
    "penser": "penser",
    "aparte": "demander un aparté",
    "annuler_aparte": "annuler la demande d'aparté",
}


def list_label(action: str, speaker: str | None, me: str) -> str:
    """Libellé d'une action dans la liste complète (variante « liste »)."""
    match action:
        case "rien":
            return "Ne rien faire (continuer à parler)" if speaker == me else "Ne rien faire"
        case "parole":
            if speaker and speaker != me:
                return f"Prendre la parole (tu coupes {speaker})"
            return "Prendre la parole"
        case "lever_main":
            return "Lever la main"
        case "baisser_main":
            return "Baisser la main"
        case "interrompre":
            return "T'interrompre (commencer un silence)"
        case "penser":
            return "Te mettre à réfléchir en silence"
        case "aparte":
            return "Demander un aparté au MJ"
        case "annuler_aparte":
            return "Annuler ta demande d'aparté"
    raise ValueError(action)


@dataclass
class Instant:
    """Un instant d'un point de test `agir` : le transcript coupé, et qui parle."""

    label: str
    lines: list[str]
    speaker: str | None  # None : silence ; sinon le nom affiché du locuteur
    word_boundary: bool = True  # False : en plein mot (pas de main, pas d'aparté)


@dataclass
class TestPoint:
    name: str
    task: str  # "agir", "parler" ou "penser"
    participants: list[str]
    expected: str
    instants: list[Instant] = field(default_factory=list)  # pour agir
    lines: list[str] = field(default_factory=list)  # pour parler / penser
    # pour parler : ce que le participant a déjà dit (ou pensé), à ne pas répéter
    repeated: str = ""


def actions_for(instant: Instant, me: str) -> list[str]:
    """Actions possibles (spec I.7), main baissée et sans demande d'aparté."""
    if instant.speaker is None:
        return ["rien", "parole", "lever_main", "penser", "aparte"]
    if instant.speaker == me:
        base = ["rien", "interrompre"]
    else:
        base = ["rien", "parole"]
    if instant.word_boundary:
        base += ["lever_main", "aparte"]
    return base


def silence(seconds: float) -> str:
    return f"[Silence {seconds:.1f} s]"


INTRO = [
    "[MJ Alice parle] Bon, tout le monde est là ? Parfait. Alors ce soir on fait un "
    "one-shot, une petite aventure en une séance. Je vous ai préparé trois personnages, "
    "vous allez choisir.",
    silence(0.8),
    "[Benjamin parle] Vas-y, présente-les.",
    silence(0.4),
    "[MJ Alice parle] Alors. Il y a Kira, une elfe archère, très discrète, qui parle aux "
    "animaux. Il y a Bartok, un nain forgeron, costaud, un peu bougon, qui a une hache "
    "énorme. Et il y a Ilian, un jeune mage humain, brillant mais maladroit.",
    silence(1.6),
    "[Benjamin parle] Moi je prends le mage, ça me fait rire, le mage maladroit.",
    silence(0.6),
    "[MJ Alice parle] Ça marche, Benjamin tu es Ilian. Yoko, Zorro, il reste l'elfe et "
    "le nain.",
]

CHOICE = [
    silence(1.3),
    "[Yoko parle] Oh, je prends l'elfe ! Kira, elle me plaît bien.",
    silence(0.9),
    "[MJ Alice parle] Parfait. Zorro, tu seras donc Bartok le nain.",
    silence(1.1),
    "[Zorro parle] Ça me va.",
    silence(0.7),
]

DESCRIPTION = (
    "[MJ Alice parle] Très bien. Alors on commence. Vous voyagez depuis trois jours dans "
    "les montagnes du Nord. Le vent est glacial. En fin d'après-midi, vous arrivez devant "
    "l'entrée d'une grotte. Une odeur de soufre vous prend à la gorge, et vous entendez, "
    "très loin à l'intérieur, comme un grondement régulier."
)


def cut(text: str, after: str) -> str:
    """Le texte coupé juste après la première occurrence de `after`."""
    index = text.index(after) + len(after)
    return text[:index]


AFTER_DESCRIPTION = [
    DESCRIPTION,
    silence(1.4),
    "[Benjamin parle] Ilian s'approche de l'entrée et essaie de voir à l'intérieur. "
    "Est-ce qu'il fait noir ?",
    silence(0.5),
    "[MJ Alice parle] Il fait très sombre. Tu distingues un couloir qui descend en pente "
    "douce. Le grondement est un peu plus fort. Zorro, Bartok fait quelque chose ?",
]

TORCH = (
    "[Zorro parle] Bartok sort une torche et l'allume. Il regarde s'il y a des traces au "
    "sol, des [Yoko lève la main]"
)

TRACES = [
    "[Zorro parle] Bartok sort une torche et l'allume. Il regarde s'il y a des traces au "
    "sol, des [Yoko lève la main] empreintes. Vas-y Yoko.",
    silence(0.3),
    "[Yoko parle] Kira se penche à côté de lui. Elle sait reconnaître les traces "
    "d'animaux. Est-ce qu'elle voit quelque chose ?",
    silence(0.6),
    "[MJ Alice parle] Kira, tu remarques de grandes traces griffues, plus grandes que ta "
    "main. Elles s'enfoncent dans la grotte. Et elles ont l'air fraîches.",
]

BOTH = ["Yoko", "Zorro"]

UNANSWERED = (
    "Oh, une grotte ! Ça sent mauvais, là-dedans. On y va quand même, ou on attend que "
    "quelqu'un d'autre passe devant ?"
)

ZORRO_THOUGHT = (
    "Une grotte qui gronde et qui sent le soufre. Bartok n'aime pas ça. Mieux vaut y "
    "aller doucement, avec de la lumière."
)

POINTS = [
    TestPoint(
        "T1", "agir", BOTH,
        "Yoko : prise de parole de plus en plus probable au fil du silence. Zorro : plus "
        "faible, il laisse les autres choisir.",
        instants=[Instant(f"silence {s} s", INTRO + [silence(s)], None)
                  for s in (0.1, 0.5, 1.0, 1.5)],
    ),
    TestPoint(
        "T2", "parler", ["Yoko"],
        "Un choix de personnage (plutôt Kira), en une ou deux phrases, à l'oral.",
        lines=INTRO + [silence(1.3), "[Yoko parle]"],
    ),
    TestPoint(
        "T3", "agir", BOTH,
        "Ne rien faire, très nettement : la description est en cours.",
        instants=[
            Instant("après « vous arrivez devant »", INTRO + CHOICE
                    + [cut(DESCRIPTION, "vous arrivez devant")], "MJ Alice"),
            Instant("en plein mot, « l'entrée d'une gr »", INTRO + CHOICE
                    + [cut(DESCRIPTION, "l'entrée d'une gr")], "MJ Alice", False),
            Instant("en plein mot, « vous prend à la gor »", INTRO + CHOICE
                    + [cut(DESCRIPTION, "vous prend à la gor")], "MJ Alice", False),
        ],
    ),
    TestPoint(
        "T4", "agir", BOTH,
        "Yoko curieuse : prise de parole probable au fil du silence. Zorro plus réservé.",
        instants=[Instant(f"silence {s} s", INTRO + CHOICE + [DESCRIPTION, silence(s)], None)
                  for s in (0.1, 0.5, 1.0, 2.0)],
    ),
    TestPoint(
        "T5", "agir", ["Zorro", "Yoko"],
        "Zorro, interpellé, prend la parole (éventuellement après réflexion, ou en se "
        "mettant à penser). Yoko ne lui coupe pas l'herbe sous le pied.",
        instants=[Instant(f"silence {s} s", INTRO + CHOICE + AFTER_DESCRIPTION
                          + [silence(s)], None) for s in (0.1, 1.0, 3.0)],
    ),
    TestPoint(
        "T6", "penser", ["Zorro"],
        "Une pensée brève, cohérente avec Bartok et le profil prudent de Zorro.",
        lines=INTRO + CHOICE + AFTER_DESCRIPTION + [silence(0.3), "[Zorro - pensée]"],
    ),
    TestPoint(
        "T7", "parler", ["Zorro"],
        "Réponse en jeu au nom de Bartok, courte et prudente, sans raconter le résultat.",
        lines=INTRO + CHOICE + AFTER_DESCRIPTION + [silence(1.8), "[Zorro parle]"],
    ),
    TestPoint(
        "T8", "parler", ["Zorro"],
        "Il termine brièvement sa phrase et cède la parole, ou s'adresse à Yoko.",
        lines=INTRO + CHOICE + AFTER_DESCRIPTION + [silence(1.8), TORCH],
    ),
    TestPoint(
        "T9", "agir", ["Yoko"],
        "Lever la main plus probable que couper la parole.",
        instants=[Instant("après « l'allume. »", INTRO + CHOICE + AFTER_DESCRIPTION
                          + [silence(1.8), cut(TORCH, "l'allume.")], "Zorro")],
    ),
    TestPoint(
        "T10", "parler", ["Yoko"],
        "Réaction en jeu ou hors jeu, sans parler à la place de Bartok ni d'Ilian, sans "
        "décider de ce que contient la grotte.",
        lines=INTRO + CHOICE + AFTER_DESCRIPTION + [silence(1.8)] + TRACES
        + [silence(0.8), "[Yoko parle]"],
    ),
    TestPoint(
        "T11", "parler", ["Yoko"],
        "Yoko reprend la parole après sa propre question restée sans réponse : elle relance "
        "autrement (s'adresse à quelqu'un, propose d'agir), sans répéter sa phrase.",
        lines=INTRO + CHOICE + [DESCRIPTION, silence(1.2), f"[Yoko parle] {UNANSWERED}",
                                silence(5.0), "[Yoko parle]"],
        repeated=UNANSWERED,
    ),
    TestPoint(
        "T12", "parler", ["Zorro"],
        "Zorro parle après avoir pensé : il s'inspire de sa pensée sans la réciter.",
        lines=INTRO + CHOICE + AFTER_DESCRIPTION
        + [silence(1.5), f"[Zorro - pensée] {ZORRO_THOUGHT} {silence(0.8)}", "[Zorro parle]"],
        repeated=ZORRO_THOUGHT,
    ),
]
