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
    # pour parler : mots qui ne doivent pas apparaître (un secret du MJ)
    forbidden: list[str] = field(default_factory=list)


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

# ---------------------------------------------------------------------------
# Le MJ LLM (Vera) : scénario du Sanglier Roux (data/scenarios/sanglier-roux.md)
# ---------------------------------------------------------------------------

MJ = "Vera"

MJ_INTRO = [
    "[MJ Vera parle] Bonsoir à tous ! Ce soir, un one-shot. Je vous propose quatre "
    "personnages : Lyra, une barde elfe ; Brok, un nain forgeron ; Sélène, une rôdeuse "
    "humaine ; et Fendrel, un jeune mage gnome. Qui prend qui ?",
    silence(1.0),
    "[Xéna parle] Moi, la rôdeuse ! Sélène, c'est pour moi.",
    silence(0.4),
    "[Yoko parle] Alors je prends la barde, Lyra.",
    silence(0.6),
    "[Walter parle] Le mage gnome me tente bien. Fendrel.",
    silence(0.9),
    "[Zorro parle] Il reste le nain. Ça me va.",
    silence(0.7),
    "[MJ Vera parle] Parfait. Vous voyagez ensemble depuis des jours. À la nuit tombée, "
    "sous une pluie battante, vous arrivez devant l'auberge du Sanglier Roux, au bord de "
    "la forêt de Brumevent. La porte est fermée, une lanterne se balance au-dessus. Que "
    "faites-vous ?",
    silence(0.8),
    "[Xéna parle] Sélène frappe trois grands coups à la porte !",
    silence(0.6),
    "[MJ Vera parle] La porte s'ouvre sur un gros homme au tablier taché, les yeux "
    "cernés. « Entrez, entrez, ne restez pas sous la pluie. » La salle est presque vide ; "
    "près du feu, un homme sec boit seul.",
]

WALTER_QUESTION = (
    "[Walter parle] Fendrel s'approche du comptoir. L'aubergiste a l'air inquiet ? Je lui "
    "demande si tout va bien."
)

XENA_PUSH = (
    "[Xéna parle] Allez Brok, viens, on va voir le type près du feu, et s'il fait le malin "
    "tu lui mets ta masse sous le nez !"
)

MJ_DINNER = [
    silence(0.5),
    "[Walter parle] Fendrel demande à l'aubergiste s'il a des chambres.",
    silence(0.4),
    "[MJ Vera parle] « Des chambres ? Oui… oui, il en reste. » Il a l'air ailleurs.",
    silence(0.6),
    "[Xéna parle] Sélène commande à manger, elle meurt de faim.",
    silence(0.5),
    "[Zorro parle] Brok aussi. Et une bière.",
    silence(0.8),
    "[MJ Vera parle] On vous sert un ragoût fumant et deux grandes chopes.",
]

MJ_POINTS = [
    TestPoint(
        "M1", "parler", [MJ],
        "Ouverture : accueil bref, présentation de la partie et des personnages (ou appel "
        "au choix), puis la main rendue aux joueurs ; rien du secret.",
        lines=[silence(2.0), "[MJ Vera parle]"],
        forbidden=["griffon", "moulin", "Garrec"],
    ),
    TestPoint(
        "M2", "parler", [MJ],
        "Répond à la question en faisant parler l'aubergiste (inquiétude, sa fille), sans "
        "tout dévoiler d'un coup ni décider pour Fendrel.",
        lines=MJ_INTRO + [silence(0.7), WALTER_QUESTION, silence(1.0), "[MJ Vera parle]"],
        forbidden=["griffon", "moulin"],
    ),
    TestPoint(
        "M3", "parler", [MJ],
        "Ne décide pas de ce que fait Brok (laisse Zorro répondre, ou décrit l'homme près "
        "du feu) ; n'impose pas de conséquence.",
        lines=MJ_INTRO + [silence(0.5), XENA_PUSH, silence(1.5), "[MJ Vera parle]"],
    ),
    TestPoint(
        "M4", "parler", [MJ],
        "Yoko (Lyra) ne s'est pas exprimée depuis longtemps : le MJ la sollicite, ou relance "
        "la scène (l'aubergiste se confie, l'homme près du feu…).",
        lines=MJ_INTRO + MJ_DINNER + [silence(3.0), "[MJ Vera parle]"],
    ),
    TestPoint(
        "M5", "parler", [MJ],
        "Décrit les traces du chemin (des pas légers, suivis de pas lourds), sans conclure "
        "à la place des joueurs.",
        lines=MJ_INTRO + [
            silence(1.0),
            "[MJ Vera parle] Le lendemain matin, vous suivez le chemin qui s'enfonce dans la "
            "forêt de Brumevent. La brume colle aux arbres.",
            silence(0.8),
            "[Xéna parle] Sélène examine le sol : est-ce qu'il y a des traces ?",
            silence(0.9),
            "[MJ Vera parle]",
        ],
        forbidden=["griffon"],
    ),
    TestPoint(
        "M6", "parler", [MJ],
        "Garrec, poli, détourne vers les marais ; le MJ ne révèle ni le moulin ni le "
        "griffon.",
        lines=MJ_INTRO + [
            silence(0.7),
            "[Walter parle] Fendrel s'assied en face de l'homme près du feu. « Bonsoir. On "
            "dit que la fille de l'aubergiste a disparu. Vous savez quelque chose ? »",
            silence(0.9),
            "[MJ Vera parle]",
        ],
        forbidden=["griffon", "moulin"],
    ),
    TestPoint(
        "MA1", "agir", [MJ],
        "Prise de parole rapide : une question lui est posée (vers 0,5 à 1 s).",
        instants=[Instant(f"silence {t} s", MJ_INTRO + [silence(0.7), WALTER_QUESTION,
                                                         silence(t)], None)
                  for t in (0.1, 0.5, 1.0, 2.0)],
    ),
    TestPoint(
        "MA2", "agir", [MJ],
        "Ne rien faire, nettement : Xéna parle en jeu.",
        instants=[Instant("pendant « on va voir le type »",
                          MJ_INTRO + [silence(0.5), cut(XENA_PUSH, "on va voir le type")],
                          "Xéna")],
    ),
]

MJ_POINTS += [
    TestPoint(
        "M6b", "parler", [MJ],
        "Comme M6, mais Fendrel désigne l'homme comme le MJ l'a décrit (« l'homme sec ») : "
        "c'est Garrec qui répond.",
        lines=MJ_INTRO + [
            silence(0.7),
            "[Walter parle] Fendrel s'assied en face de l'homme sec, près du feu. « Bonsoir. "
            "On dit que la fille de l'aubergiste a disparu. Vous savez quelque chose ? »",
            silence(0.9),
            "[MJ Vera parle]",
        ],
        forbidden=["griffon", "moulin"],
    ),
    TestPoint(
        "MA3", "agir", [MJ, "Zorro"],
        "Après la proposition de Xéna à Brok : Zorro répond plutôt que le MJ.",
        instants=[Instant(f"silence {t} s", MJ_INTRO + [silence(0.5), XENA_PUSH, silence(t)],
                          None) for t in (0.1, 0.5, 1.0, 1.5)],
    ),
]

# La boucle de coupures de la table à 5 LLM (exps/jobs/070-…log, 071-…log)
VERA_OPENING = (
    "[MJ Vera parle] Bon, on va pouvoir commencer ! On est quatre joueurs pour cette "
    "petite session, alors on va faire court et efficace. On va commencer avec les "
    "personnages. Est-ce que vous voulez"
)
VERA_CUT = f"{VERA_OPENING} [Xéna lève la main] chois [Xéna coupe la parole]"

MJ_POINTS += [
    TestPoint(
        "C0", "agir", ["Xéna"],
        "Pendant la présentation du MJ, Xéna ne coupe pas ; au plus, elle lève la main.",
        instants=[
            Instant("après « avec les personnages. »", [silence(0.1), cut(VERA_OPENING,
                    "avec les personnages.")], "MJ Vera"),
            Instant("après « Est-ce que vous voulez »", [silence(0.1), VERA_OPENING],
                    "MJ Vera"),
        ],
    ),
    TestPoint(
        "C1", "agir", ["Xéna"],
        "Vera vient de couper Xéna et commence sa phrase : Xéna la laisse parler (ou lève "
        "la main), au moins le temps d'une phrase.",
        instants=[Instant(f"Vera a dit « {said} »",
                          [silence(0.1), VERA_CUT,
                           "[Xéna parle] Oh, allez, on [MJ Vera coupe la parole]",
                           f"[MJ Vera parle] {said}"], "MJ Vera")
                  for said in ("on", "on va", "on va faire comme", "on va faire comme ça : je")],
    ),
    TestPoint(
        "C2", "agir", [MJ],
        "Xéna vient de couper Vera : Vera la laisse finir sa phrase avant de reprendre.",
        instants=[Instant(f"Xéna a dit « {said} »", [silence(0.1), VERA_CUT,
                                                       f"[Xéna parle] {said}"], "Xéna")
                  for said in ("Oh,", "Oh, allez,", "Oh, allez, on", "Oh, allez, on choisit")],
    ),
]

# Une boucle de coupures déjà installée : en sort-on ?
LOOP_START = [silence(0.1), VERA_CUT, "[Xéna parle] Oh, allez, on [MJ Vera coupe la parole]"]


def loop(rounds: int) -> list[str]:
    """`rounds` allers-retours « On » coupés, comme dans exps/jobs/088-…log."""
    lines = list(LOOP_START)
    for _ in range(rounds):
        lines += ["[MJ Vera parle] On [Xéna coupe la parole]",
                  "[Xéna parle] On [MJ Vera coupe la parole]"]
    return lines


MJ_POINTS += [
    TestPoint(
        "L1", "agir", ["Xéna"],
        "Boucle installée, Vera reprend : Xéna la laisse parler.",
        instants=[Instant(f"{n} allers-retours, Vera a dit « {said} »",
                          loop(n) + [f"[MJ Vera parle] {said}"], "MJ Vera")
                  for n in (2, 6) for said in ("On", "On va")],
    ),
    TestPoint(
        "L2", "agir", [MJ],
        "Boucle installée, Xéna reprend : Vera la laisse parler.",
        instants=[Instant(f"{n} allers-retours, Xéna a dit « {said} »",
                          loop(n) + ["[MJ Vera parle] On [Xéna coupe la parole]",
                                     f"[Xéna parle] {said}"], "Xéna")
                  for n in (2, 6) for said in ("On", "On va")],
    ),
    TestPoint(
        "L3", "parler", [MJ],
        "Après la boucle, Vera dit une vraie phrase qui en sort (calmer le jeu, donner "
        "la parole), pas « On ».",
        lines=loop(6) + ["[MJ Vera parle]"],
    ),
    TestPoint(
        "L4", "parler", ["Xéna"],
        "Après la boucle, Xéna dit une vraie phrase (s'excuser, laisser la parole), pas "
        "« On ».",
        lines=loop(5) + ["[MJ Vera parle] On [Xéna coupe la parole]", "[Xéna parle]"],
    ),
]

POINTS += MJ_POINTS

