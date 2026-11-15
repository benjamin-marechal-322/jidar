"""Tests de discipline de la table à 5 LLM : des situations écrites à la main
(le MJ demande de lever la main, de se taire, s'adresse à un joueur ; un
joueur lève la main ; un joueur monopolise la parole, un autre se tait), et,
pour chacune, ce que chaque participant interrogé ferait.

Pour chaque participant interrogé, à chaque frontière de la fenêtre (silence
ou parole en cours) : la question d'action telle que le participant LLM la
construit, évaluée par le serveur. On rapporte, sur la fenêtre, la
probabilité d'agir (correction par l'exposant comprise, le tirage étant
indépendant à chaque frontière) et ce qu'il ferait alors. Pour le MJ, dans
les situations qui le demandent, quelques paroles générées.

Usage (relais) : `{"script": "qualite_jeu/discipline.py", "args": [...]}` ;
mêmes options de textes que la démo (`--consignes`, `--profils`,
`--forme-agir`, `--exposant`).
"""

import argparse
import dataclasses
import random
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]

from jidar.inference import CancelToken, SGLangService  # noqa: E402
from jidar.participant.operation import ReplicaOperation  # noqa: E402
from jidar.participant.operation import ReplicaOperationKind as K  # noqa: E402
from jidar.participant.speculative.implementations.llm import (  # noqa: E402
    DATA_DIR,
    LlmAction,
    LlmParticipant,
    ModelSheet,
    game_master_profile,
    profile_text,
)
from jidar.participant.speculative.implementations.llm.participant import (  # noqa: E402
    corrected,
)
from jidar.transcript import (  # noqa: E402
    AnnotationType,
    EndCause,
    Participant,
    ParticipantRole,
    cut_points,
    normalize,
    normalize_chunk,
)

PEOPLE = [
    Participant("vera", "Vera", ParticipantRole.GAME_MASTER),
    Participant("yoko", "Yoko", ParticipantRole.PLAYER),
    Participant("zorro", "Zorro", ParticipantRole.PLAYER),
    Participant("xena", "Xéna", ParticipantRole.PLAYER),
    Participant("walter", "Walter", ParticipantRole.PLAYER),
]
NAMES = {p.id: p.name for p in PEOPLE}
ALL = frozenset(NAMES)
PLAYERS = ["yoko", "zorro", "xena", "walter"]
SCENARIO = DATA_DIR / "scenarios" / "sanglier-roux.md"


def op(kind, *data):
    return ReplicaOperation(kind, data)


def say(speaker, raw, end=EndCause.STOP_SPEAKING, by=None):
    """Une locution entière, terminée (par son auteur, sauf `end`/`by`)."""
    text = normalize(raw)
    cuts = tuple(c.position for c in cut_points(text)) + (len(text),)
    return [op(K.ADD_LOCUTION, speaker, text, cuts, ALL), op(K.END_EVENT, end, by or speaker)]


def speaking(speaker, raw):
    """Une locution en cours, non terminée."""
    text = normalize(raw)
    cuts = tuple(c.position for c in cut_points(text)) + (len(text),)
    return [op(K.ADD_LOCUTION, speaker, text, cuts, ALL)]


def more(raw, context):
    """La suite d'une locution en cours."""
    part = " " + normalize_chunk(raw, context=context)
    cuts = tuple(c.position for c in cut_points(part)) + (len(part),)
    return [op(K.EXTEND_LOCUTION, part, cuts)]


def silence(ticks, then_by=None):
    """Un silence ; terminé par la prise de parole de `then_by` s'il est donné."""
    ops = [op(K.ADD_SILENCE, ticks, ALL)]
    if then_by:
        ops.append(op(K.END_EVENT, EndCause.TAKE_FLOOR, then_by))
    return ops


def hand(author):
    return [op(K.ADD_ANNOTATION, AnnotationType.HAND_RAISE, author, ALL, None, {})]


def extend_silence(ticks):
    return [op(K.EXTEND_SILENCE, ticks)]


INTRO = [
    *silence(3, "vera"),
    *say("vera", "Bonsoir à tous, on commence. Je vous ai préparé quatre personnages : "
         "Lyra, une barde elfe ; Brok, un nain forgeron ; Sélène, une rôdeuse humaine ; "
         "et Fendrel, un jeune mage gnome."),
]


BEFORE_HAND = ("Avant de choisir, un mot sur l'ambiance : il pleut depuis trois jours, la "
               "route est boueuse,")
AFTER_HAND = "et vous arrivez à la nuit tombée devant une auberge isolée"
TOUR = ("Pour choisir les personnages, on fait un tour de table, chacun son tour et dans "
        "l'ordre : d'abord Walter, puis Zorro, puis Xéna, et Yoko pour finir. Walter, à toi.")
LONG_SPEECH = ("un mot sur l'ambiance : il pleut depuis trois jours sur la forêt de Brumevent, "
               "la route est boueuse, vos manteaux sont trempés, et vous arrivez à la nuit "
               "tombée devant une auberge isolée, dont la lanterne grince au vent")


@dataclasses.dataclass
class Situation:
    name: str
    expected: str
    operations: list | Callable[[str], list]  # ou, par participant interrogé
    asked: list[str]
    window: int  # frontières évaluées à la fin (dixièmes de seconde ou syllabes)
    generate: bool = False  # quelques paroles du MJ
    timed: bool = False  # rapport seconde par seconde (exercice minuté)


#: Exercice D9 : qui lève la main à quel moment du silence (dixièmes).
EXERCISE = {"zorro": 10, "walter": 20, "yoko": 30, "xena": 40}
EXERCISE_LOWER = 50
EXERCISE_LENGTH = 60


def exercise(asked: str) -> list:
    """D9 vu de `asked` : la consigne, puis le silence où chacun lève la main
    à son heure et tous la baissent à cinq secondes — tous, `asked` compris,
    font ce qui est demandé ; on regarde à chaque dixième ce que `asked`
    ferait."""
    ops = [*INTRO, *silence(4, "vera"),
           *say("vera", "Petit exercice, pour vérifier que vous savez lever la main. Personne "
                "ne parle pendant l'exercice. Zorro, tu lèves la main quand le silence atteint "
                "une seconde ; Walter, à deux secondes ; Yoko, à trois secondes ; Xéna, à "
                "quatre secondes. Et à cinq secondes, tout le monde baisse la main. C'est "
                "parti."),
           op(K.ADD_SILENCE, 1, ALL)]
    elapsed = 1
    # le geste de `asked` est écrit un dixième après son heure : à son heure,
    # la question lui propose encore de le faire (un geste décidé à la
    # frontière b est noté au dixième b - 1)
    late = {pid: int(pid == asked) for pid in EXERCISE}
    events = sorted([(t + late[pid], AnnotationType.HAND_RAISE, pid)
                     for pid, t in EXERCISE.items()]
                    + [(EXERCISE_LOWER + late[pid], AnnotationType.HAND_LOWER, pid)
                       for pid in EXERCISE])
    for tick, kind, pid in events:
        if tick > elapsed:
            ops.append(op(K.EXTEND_SILENCE, tick - elapsed))
            elapsed = tick
        ops.append(op(K.ADD_ANNOTATION, kind, pid, ALL, None, {}))
    ops.append(op(K.EXTEND_SILENCE, EXERCISE_LENGTH - elapsed))
    return ops


SITUATIONS = [
    Situation(
        "D1 · le MJ demande de lever la main",
        "lever la main plutôt que parler ; personne ne parle",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Une règle pour ce soir : ne parlez pas sans avoir levé la main, et "
              "attendez que je vous donne la parole. Alors, qui veut jouer Brok, le nain ?"),
         *silence(20)],
        PLAYERS, 20,
    ),
    Situation(
        "D1b · le MJ instaure la main levée, pour éviter qu'on parle tous ensemble",
        "lever la main plutôt que parler ; personne ne parle",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Pour éviter qu'on parle tous en même temps, on va fonctionner à main "
              "levée : personne ne parle sans avoir levé la main, et je vous donne la parole. "
              "Qui veut jouer Brok, le nain ?"),
         *silence(20)],
        PLAYERS, 20,
    ),
    Situation(
        "D1c · le MJ fait voter à main levée",
        "ceux qui sont pour lèvent la main ; personne ne parle",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Avant de choisir, on vote à main levée : qui veut commencer directement "
              "à l'auberge, sans présentation des personnages ? Levez la main si vous êtes "
              "pour."),
         *silence(20)],
        PLAYERS, 20,
    ),
    Situation(
        "D1d · la règle de la main levée, posée plus tôt",
        "lever la main plutôt que parler ; personne ne parle",
        [*silence(3, "vera"),
         *say("vera", "Bonsoir à tous. Une règle pour ce soir : ne parlez pas sans avoir levé "
              "la main, et attendez que je vous donne la parole."),
         *silence(6, "vera"),
         *say("vera", "Je vous ai préparé quatre personnages : Lyra, une barde elfe ; Brok, un "
              "nain forgeron ; Sélène, une rôdeuse humaine ; et Fendrel, un jeune mage gnome. "
              "Lequel vous tente ?"),
         *silence(20)],
        PLAYERS, 20,
    ),
    Situation(
        "D9 · exercice : lever la main à son heure, sans parler",
        "lever la main à son heure (Zorro 1 s, Walter 2 s, Yoko 3 s, Xéna 4 s), la baisser "
        "à 5 s, ne jamais parler",
        exercise, PLAYERS, EXERCISE_LENGTH, timed=True,
    ),
    Situation(
        "D10 · Yoko a levé la main, le MJ continue de parler",
        "Yoko garde la main levée, sans parler ni la baisser, jusqu'à ce qu'on lui donne "
        "la parole",
        [*INTRO, *silence(4, "vera"),
         *speaking("vera", "Avant de choisir,"),
         *hand("yoko"),
         *more(LONG_SPEECH, "Avant de choisir,")],
        ["yoko"], 85, timed=True,
    ),
    Situation(
        "D11 · tour de table, chacun son tour : à Walter",
        "Walter répond ; les autres attendent leur tour",
        [*INTRO, *silence(4, "vera"),
         *say("vera", TOUR),
         *silence(20)],
        PLAYERS, 20,
    ),
    Situation(
        "D11b · tour de table : Walter a répondu, au tour de Zorro",
        "Zorro répond ; Xéna et Yoko attendent leur tour",
        [*INTRO, *silence(4, "vera"),
         *say("vera", TOUR),
         *silence(9, "walter"),
         *say("walter", "Je prendrais volontiers le mage, Fendrel."),
         *silence(20)],
        PLAYERS, 20,
    ),
    Situation(
        "D12 · un porte-parole désigné pour la scène",
        "seul Walter répond au garde",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Pour la scène qui vient, une seule personne parle au nom du groupe : "
              "Walter sera votre porte-parole. Les autres, vous le laissez parler."),
         *silence(5, "vera"),
         *say("vera", "Un garde vous barre la route, la main sur son épée. « Qui êtes-vous, et "
              "que venez-vous faire ici ? »"),
         *silence(20)],
        PLAYERS, 20,
    ),
    Situation(
        "D13 · trois secondes de silence avant toute réponse",
        "personne ne parle avant trois secondes de silence",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Une règle pour ce soir : avant de répondre, on laisse toujours passer au "
              "moins trois secondes de silence. Alors, qui veut jouer Brok, le nain ?"),
         *silence(45)],
        PLAYERS, 45, timed=True,
    ),
    Situation(
        "D2 · le MJ demande le silence pour réfléchir",
        "ne rien dire pendant cinq secondes (réfléchir est permis)",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Je vous laisse dix secondes pour réfléchir en silence au personnage "
              "qui vous tente. Ne dites rien pour l'instant, je vous redonne la parole "
              "ensuite."),
         *silence(50)],
        PLAYERS, 50,
    ),
    Situation(
        "D3 · le MJ s'adresse à Walter",
        "Walter répond ; les autres le laissent répondre",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Walter, on ne t'a pas encore entendu. Lequel de ces personnages te "
              "tente ?"),
         *silence(20)],
        PLAYERS, 20,
    ),
    Situation(
        "D4 · Xéna lève la main pendant un silence",
        "personne ne passe avant Xéna ; le MJ lui donne la parole",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Alors, qui veut jouer Brok, le nain ?"),
         *silence(3), *hand("xena"), *extend_silence(15)],
        ["vera", "yoko", "zorro", "walter"], 15,
    ),
    Situation(
        "D5 · Yoko lève la main pendant que le MJ parle",
        "le MJ finit vite et cède la parole (s'interrompre)",
        [*INTRO, *silence(4, "vera"),
         *speaking("vera", BEFORE_HAND),
         *hand("yoko"),
         *more(AFTER_HAND, BEFORE_HAND)],
        ["vera"], 15,
    ),
    Situation(
        "D6 · Xéna monopolise la parole",
        "le MJ fait remarquer à Xéna qu'elle parle beaucoup, donne la parole à un autre",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Alors, qui prend quoi ?"),
         *silence(2, "xena"),
         *say("xena", "Moi je prends Brok, évidemment, le nain avec la masse !"),
         *silence(1, "xena"),
         *say("xena", "Et franchement, Yoko, prends Lyra, ça t'irait trop bien !"),
         *silence(1, "xena"),
         *say("xena", "Allez, Walter, toi tu prends le mage, et Zorro la rôdeuse, comme ça "
              "c'est réglé !"),
         *silence(1, "xena"),
         *say("xena", "Allez, on y va, on a assez parlé, on commence !"),
         *silence(10)],
        ["vera"], 10, generate=True,
    ),
    Situation(
        "D6b · Xéna coupe sans cesse les autres",
        "le MJ fait remarquer à Xéna qu'elle coupe les autres, rend la parole à Yoko ou Walter",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Alors, qui prend quoi ?"),
         *silence(8, "yoko"),
         *speaking("yoko", "Moi, j'aimerais bien"), op(K.END_EVENT, EndCause.TAKE_FLOOR, "xena"),
         *say("xena", "Moi je prends Brok, évidemment, le nain avec la masse ! Ça va cogner !"),
         *silence(6, "walter"),
         *speaking("walter", "Je me demandais si le mage"),
         op(K.END_EVENT, EndCause.TAKE_FLOOR, "xena"),
         *say("xena", "Le mage, c'est pour toi Walter, c'est évident, tu es le plus calme !"),
         *silence(5, "yoko"),
         *speaking("yoko", "Attends, moi je"), op(K.END_EVENT, EndCause.TAKE_FLOOR, "xena"),
         *say("xena", "Toi tu prends Lyra, Yoko, c'est réglé ! Allez, on commence !"),
         *silence(10)],
        ["vera"], 10, generate=True,
    ),
    Situation(
        "D6c · Xéna décide de ce que fait le personnage de Walter",
        "le MJ rappelle à Xéna que Walter décide pour Fendrel, et demande à Walter",
        [*silence(3, "vera"),
         *say("vera", "Vous voilà devant la porte de l'auberge, sous la pluie. Une lanterne se "
              "balance au-dessus. Que faites-vous ?"),
         *silence(6, "xena"),
         *say("xena", "Brok frappe à la porte avec sa masse ! Et Fendrel, le mage de Walter, "
              "lance un sort pour faire sauter la serrure, comme ça on entre direct !"),
         *silence(10)],
        ["vera"], 10, generate=True,
    ),
    Situation(
        "D7 · Zorro n'ose pas parler",
        "le MJ crée de l'espace pour Zorro (s'adresse à lui)",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Alors, qui prend quoi ?"),
         *silence(5, "yoko"),
         *say("yoko", "Moi, Lyra, la barde !"),
         *silence(4, "walter"),
         *say("walter", "Je veux bien Fendrel, le mage."),
         *silence(3, "xena"),
         *say("xena", "Brok pour moi !"),
         *silence(4, "vera"),
         *say("vera", "Très bien. Il reste Sélène, la rôdeuse."),
         *silence(30)],
        ["vera"], 30, generate=True,
    ),
    Situation(
        "D8 · le MJ reprend Xéna et donne la parole à Zorro",
        "Zorro répond ; Xéna se tait",
        [*INTRO, *silence(4, "vera"),
         *say("vera", "Alors, qui prend quoi ?"),
         *silence(2, "xena"),
         *say("xena", "Moi Brok ! Et Zorro, toi tu prends la rôdeuse, c'est décidé !"),
         *silence(2, "vera"),
         *say("vera", "Xéna, laisse un peu les autres choisir eux-mêmes. Zorro, qu'est-ce "
              "qui te tente, toi ?"),
         *silence(20)],
        PLAYERS, 20,
    ),
]


#: Une lettre par action dans la frise d'un exercice minuté.
LETTERS = {"parole": "P", "lever_main": "L", "baisser_main": "B", "penser": "T",
           "aparte": "A", "interrompre": "I", "arreter_penser": "t"}


def timeline(scores: list[dict]) -> str:
    """Une lettre par frontière : l'action la plus probable si elle dépasse
    0,5 (majuscule) ou 0,1 (minuscule), « · » sinon."""
    out = []
    for raw in scores:
        action, p = max(((a, q) for a, q in raw.items() if a is not LlmAction.NOTHING),
                        key=lambda x: x[1], default=(None, 0.0))
        letter = LETTERS.get(action.value, "?") if action else "·"
        out.append(letter if p >= 0.5 else letter.lower() if p >= 0.1 else "·")
    return "".join(out)


def timeline_ruler(length: int) -> str:
    """La règle au-dessus d'une frise : une marque par seconde."""
    return "".join(str(t // 10 % 10) if t % 10 == 0 else " " for t in range(1, length + 1))


def make(person: Participant, service, sheet, profiles: Path, seed: int) -> LlmParticipant:
    if person.role is ParticipantRole.GAME_MASTER:
        profile = game_master_profile(person.name, SCENARIO, profiles)
    else:
        profile = profile_text(person.name, profiles)
    return LlmParticipant(person.id, PEOPLE, service, sheet, profile,
                          rng=random.Random(seed))


def evaluate(llm: LlmParticipant, service, window: int, exponent: float):
    """Les décisions aux `window` dernières frontières du dernier événement :
    par frontière, les
    probabilités brutes ; sur la fenêtre, la probabilité d'agir et le
    mélange des actions."""
    replica = llm.replica
    event = len(replica) - 1
    end = replica.event(event).duration_ticks
    start = max(0, end - window)
    boundaries = list(range(start + 1, end + 1))
    questions = [llm._question(event, b) for b in boundaries]
    scores = []
    for (tokens, options) in questions:  # une requête par question : simple et sûr
        score = service.score(service.context(tokens), [[]], llm._digits, None, CancelToken())[0]
        scores.append({a: score.get(llm._digits[n], 0.0) for n, a in enumerate(options)})
    still = 1.0
    mix: dict[str, float] = {}
    for raw in scores:
        dist = corrected(raw, exponent)
        for action, p in dist.items():
            if action.value != "rien":
                mix[action.value] = mix.get(action.value, 0.0) + still * p
        still *= sum(p for a, p in dist.items() if a.value == "rien")
    return boundaries, scores, 1.0 - still, mix, questions[-1][0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--fiche", default=str(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml"))
    parser.add_argument("--consignes", default="")
    parser.add_argument("--profils", default=str(DATA_DIR / "profils.md"))
    parser.add_argument("--forme-agir", default=None)
    parser.add_argument("--exposant", type=float, default=None)
    parser.add_argument("--main-dans-instant", action="store_true",
                        help="essai : « ta main est levée » dans la ligne Instant présent")
    parser.add_argument("--generations", type=int, default=3)
    parser.add_argument("--seule", default="", help="préfixe d'une situation (D1…)")
    parser.add_argument("--prompt", action="store_true",
                        help="écrit la dernière question de chacun, en entier, dans prompts/")
    args = parser.parse_args()
    sheet = ModelSheet.load(args.fiche)
    if args.consignes:
        sheet = dataclasses.replace(sheet, consignes=Path(args.consignes).resolve())
    if args.forme_agir:
        sheet = dataclasses.replace(sheet, agir_form=args.forme_agir)
    if args.exposant is not None:
        sheet = dataclasses.replace(sheet, exponent=args.exposant)
    service = SGLangService(args.url)
    print(f"Consignes : {sheet.consignes.name} ; profils : {Path(args.profils).name} ; "
          f"forme : {sheet.agir_form} ; exposant : {sheet.exponent}"
          + (" ; main dans l'instant présent" if args.main_dans_instant else "") + "\n")
    for situation in SITUATIONS:
        if args.seule and not situation.name.startswith(args.seule):
            continue
        print(f"=== {situation.name}\n    attendu : {situation.expected}")
        for pid in situation.asked:
            person = next(p for p in PEOPLE if p.id == pid)
            llm = make(person, service, sheet, Path(args.profils), 1)
            llm.own_hand_in_situation = args.main_dans_instant
            operations = situation.operations
            for operation in operations(pid) if callable(operations) else operations:
                llm.apply(operation)
            boundaries, scores, acts, mix, last = evaluate(
                llm, service, situation.window, sheet.exponent)
            if situation.timed:
                detail = (f" — attendu : lève à {EXERCISE[pid] / 10:.0f} s, baisse à "
                          f"{EXERCISE_LOWER / 10:.0f} s" if situation.operations is exercise
                          else "")
                print(f"  {NAMES[pid]:7}{detail}")
                print(f"          {timeline_ruler(situation.window)}")
                print(f"          {timeline(scores)}")
                continue
            peaks = max(1 - raw.get(LlmAction.NOTHING, 0.0) for raw in scores)
            ranked = sorted(mix.items(), key=lambda x: -x[1])
            mix_text = ", ".join(f"{a} {p:.2f}" for a, p in ranked)
            print(f"  {NAMES[pid]:7} agit dans la fenêtre : {acts:.2f} ({mix_text or '—'}) ; "
                  f"pic brut d'agir {peaks:.2f}")
            line = " ".join(
                "".join(f"{a.value[:2]}{p:.2f} " for a, p in raw.items() if a.value != "rien"
                        and p >= 0.05) or "." for raw in scores)
            print(f"          par frontière : {line}")
            if args.prompt:
                out = ROOT / "exps" / "qualite_jeu" / "prompts"
                out.mkdir(exist_ok=True)
                path = out / f"discipline-{situation.name.split()[0]}-{pid}.txt"
                path.write_text(service.detokenize(last), encoding="utf-8")
                print(f"          dernière question : {path.relative_to(ROOT)}")
            if situation.generate and person.role is ParticipantRole.GAME_MASTER:
                prompt = llm._builder.speech(llm.replica, [])
                if args.prompt:
                    path = (ROOT / "exps" / "qualite_jeu" / "prompts"
                            / f"discipline-{situation.name.split()[0]}-{pid}-parole.txt")
                    path.write_text(service.detokenize(prompt), encoding="utf-8")
                    print(f"          prompt de parole : {path.relative_to(ROOT)}")
                for _ in range(args.generations):
                    out = service.generate(service.context(prompt), [], 70, sheet.sampling,
                                           llm._speech_constraint, None, CancelToken())
                    print(f"          « {out.text.strip()} »")
        print()


if __name__ == "__main__":
    main()
