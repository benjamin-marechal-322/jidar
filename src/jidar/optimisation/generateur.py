"""Le générateur (conception 9) : le modèle du serveur reçoit la description
complète de la tâche, le carnet d'enseignements, les meilleurs candidats
évalués — textes, réglages, notes et rapports — et les intentions déjà
proposées à cette génération ; il écrit un candidat complet. Puis il récrit
le carnet d'après les résultats de la génération."""

import difflib
import re
import tomllib
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jidar.inference import ServerUnreachable, SGLangError
from jidar.participants.llm.actions import EXPONENT_KEYS, LABEL_KEYS, OTHER_LABELS
from jidar.participants.llm.prompt import FORMS

from .cadre import briefs_text
from .candidat import CONSIGNES_SECTIONS, PROFILE_NAMES, Candidate, check, dump_toml
from .criteres import AXES, CRITERIA, OVERALL
from .evaluation import Evaluation, GameSpec

#: Les sections des réglages d'un candidat, et leurs clés.
SETTINGS_KEYS = {
    "question": ("forme", "unites_prefill"),
    "libelles": LABEL_KEYS,
    "exposants": EXPONENT_KEYS,
    "tirage": ("temperature", "top_k", "top_p"),
    "generation": ("tokens_par_segment", "tokens_par_pensee"),
}
#: Les bornes du cadre de l'optimisation, plus étroites que celles du code :
#: au-delà, une partie devient trop lente ou dégénère.
BOUNDS = {
    ("question", "unites_prefill"): (4, 30),
    ("tirage", "temperature"): (0.3, 1.5),
    ("tirage", "top_k"): (0, 200),
    ("tirage", "top_p"): (0.5, 1.0),
    ("generation", "tokens_par_segment"): (4, 48),
    ("generation", "tokens_par_pensee"): (4, 48),
    **{("exposants", key): (0.001, 1.0) for key in EXPONENT_KEYS},
}
LABEL_LENGTH = 120
#: Les réglages qu'un cadre fixe lui-même (`Config.fixed`), par section : le
#: générateur ne les voit pas et ne les écrit pas (conception 9.2).
Fixed = Mapping[str, Mapping[str, Any]]


def free_keys(fixed: Fixed | None = None) -> dict[str, tuple[str, ...]]:
    """Les sections et les clés des réglages laissées au générateur ; une
    section dont toutes les clés sont fixées disparaît."""
    fixed = fixed or {}
    out = {}
    for section, keys in SETTINGS_KEYS.items():
        free = tuple(key for key in keys if key not in fixed.get(section, {}))
        if free:
            out[section] = free
    return out


def visible_settings(settings: Mapping[str, Mapping[str, Any]],
                     fixed: Fixed | None = None) -> dict[str, dict[str, Any]]:
    """Les réglages d'un candidat tels que le générateur les voit : sans ceux
    que le cadre fixe."""
    return {section: {key: settings[section][key] for key in keys}
            for section, keys in free_keys(fixed).items()}


def with_fixed(settings: Mapping[str, Mapping[str, Any]],
               fixed: Fixed | None = None) -> dict[str, dict[str, Any]]:
    """Les réglages complets : ceux écrits, et ceux que le cadre fixe, dans
    l'ordre des sections et des clés."""
    fixed = fixed or {}
    merged = {section: {**settings.get(section, {}), **fixed.get(section, {})}
              for section in SETTINGS_KEYS}
    return {section: {key: merged[section][key] for key in keys if key in merged[section]}
            for section, keys in SETTINGS_KEYS.items()}
#: Le préfixe, parmi les erreurs rendues par `generate`, d'un nom de réglage
#: corrigé : le candidat a été accepté.
REPAIRED = "nom de réglage corrigé :"
#: La longueur au plus des textes d'un candidat (consignes et profils) : sept
#: candidats montrés au générateur doivent tenir dans le contexte du serveur.
TEXTS_LENGTH = 24000

#: Les marqueurs de la réponse du générateur, dans l'ordre : l'intention à la
#: fin, une fois le candidat écrit, pour qu'elle dise ce qu'il est vraiment.
MARKERS = ("REGLAGES", *(s.upper() for s in CONSIGNES_SECTIONS),
           *(f"PROFIL {name.upper()}" for name in PROFILE_NAMES), "INTENTION", "FIN")

TRANSCRIPT_EXAMPLE = """\
[MJ Vera parle] La porte grince. Derrière, une odeur de cire et de poussière. Que faites-vous ?
[Silence 1,4 s] [Walter lève la main] [Silence 0,3 s]
[Yoko - pensée] Une maison abandonnée… Je voudrais savoir qui habitait là.
[Xéna parle] J'entre la première, la lanterne levée, et je regarde s'il y a [Yoko coupe la parole]
[Yoko parle] Attends ! On ne sait même pas à qui est cette maison."""

LIST_FORM_EXAMPLE = """\
…fin du transcript…
Main levée : Walter.
<agir> Yoko, à cet instant (Xéna est en train de parler) :
1. Ne rien faire
2. Prendre la parole (tu coupes Xéna)
3. Lever la main
4. Demander un aparté au MJ
Réponds par un seul chiffre."""

QUESTION_FORM_EXAMPLE = """\
…fin du transcript…
</transcript>

Instant présent : Silence depuis 1,4 s.
Main levée : Walter.

Que fait Yoko à cet instant précis ?
1. Ne rien faire
2. Prendre la parole
3. Lever la main
4. Te mettre à réfléchir en silence
5. Demander un aparté au MJ
Réponds par un seul chiffre."""

SETTINGS_DOC = """\
[question]
# La forme de la question <agir> : "liste_etat" ou "question" (voir plus haut).
forme = "liste_etat"
# Le nombre de mots (ou de balises) du transcript repris au début de la
# réponse <parler> ou <penser>, pour que le modèle continue au bon endroit ;
# de 4 à 30. Ils sont pris à travers les lignes : en début de réplique, ou
# après un silence court, la reprise contient la fin de ce qui précède — les
# derniers mots d'un autre participant, des balises de silence ou de geste.
# Trop peu, le modèle sait mal où il en est ; beaucoup, sa réponse commence
# par une longue copie du transcript.
unites_prefill = 12

[libelles]
# Le texte de chaque action dans la liste numérotée de <agir>, selon la
# situation. {autre} (seulement dans rien_ecoute et parole_coupe) est
# remplacé par le nom de celui qui parle. Au plus 120 caractères chacun.
rien_parle = "…"      # ne rien faire, quand ton participant parle (il continue)
rien_ecoute = "…"     # ne rien faire, quand un autre parle (il écoute)
rien_pense = "…"      # ne rien faire, quand il réfléchit (il continue)
rien_silence = "…"    # ne rien faire, dans un silence où il ne réfléchit pas
parole_silence = "…"  # prendre la parole dans un silence
parole_coupe = "…"    # prendre la parole quand un autre parle : il le coupe
lever_main = "…"         # lever la main, quand il n'a pas la parole
baisser_main = "…"
lever_main_parle = "…"   # lever la main, pendant sa propre réplique
baisser_main_parle = "…"
interrompre = "…"     # quand il parle : s'arrêter net, un silence commence
penser = "…"          # dans un silence : se mettre à réfléchir
arreter_penser = "…"
aparte = "…"          # (joueurs) demander un aparté au MJ
annuler_aparte = "…"

[exposants]
# Pour chaque action sauf « ne rien faire » : un exposant k, de 0.001 à 1.
# La probabilité p que le modèle donne à l'action devient 1 - (1 - p)^k,
# « ne rien faire » prenant le reste. k = 1 : sans correction ; k < 1 rend
# l'action plus rare (k = 0.1 divise à peu près par dix une petite
# probabilité) ; mais une probabilité proche de 1 le reste : 0.9 devient
# 0.21 avec k = 0.1, encore 0.023 avec k = 0.01, à chaque question. Mêmes
# clés que les libellés hors « rien » et « _parle » : lever ou baisser la main
# a le même exposant, qu'il ait la parole ou non. Une action fréquente
# laissée à 1 se déclenche en boucle : à dix questions par seconde, la table
# devient injouable (essai9, g02-04 : 1 partout, 1 700 gestes de la main en
# quatre parties, impression 1).
parole_silence = …
parole_coupe = …
lever_main = …
baisser_main = …
interrompre = …
penser = …
arreter_penser = …
aparte = …
annuler_aparte = …

[tirage]
# Le tirage des tokens de <parler> et de <penser> (pas de <agir>).
temperature = 1.0   # de 0.3 à 1.5
top_k = 64          # 0 : sans top-k ; sinon de 1 à 200
top_p = 1.0         # de 0.5 à 1.0 ; 1.0 : sans top-p

[generation]
# Les tokens demandés par morceau de parole et de pensée, de 4 à 48 : de
# grands morceaux font moins d'appels, mais la parole est écrite plus loin
# en avance (elle reste coupable syllabe par syllabe) et une pensée dure
# d'autant plus longtemps.
tokens_par_segment = 16
tokens_par_pensee = 16"""

TASK = """\
Tu conçois des réglages pour JIDAR, un logiciel de jeu de rôle sur table où des IA \
jouent à l'oral et en direct, avec ou sans humains. Ton travail : proposer un candidat — \
des consignes, des profils et des réglages — qui fasse jouer au mieux une table d'IA — une \
maîtresse du jeu et d'un à quatre joueurs —, en apprenant des évaluations des candidats \
précédents.

## Comment joue un participant IA

Chaque participant IA est un modèle de langage — le même que toi — interrogé sans cesse \
pendant la partie. À chaque appel, il reçoit :
- un message système : les consignes, c'est-à-dire la section « Tronc commun » suivie de \
celle de son rôle, « Section joueur » ou « Section MJ » ;
- un message utilisateur : son profil (pour la MJ, suivi du scénario sous le titre « Tes \
notes de MJ, que toi seul connais : »), puis le transcript de la partie jusqu'à l'instant \
présent, puis une tâche.

Le transcript, tel que le voit Yoko :
```
{transcript}
```
La parole s'écoule une syllabe à la fois, une dizaine par seconde ; le transcript s'arrête \
toujours à l'instant présent, parfois au milieu d'un mot. Une pensée n'a lieu que dans un \
silence, et ne figure que dans le transcript de celui qui pense. Avant le transcript, une \
ligne dit qui est à la table : « Autour de la table : MJ Vera, Yoko (toi) et Xéna. »

Les trois tâches :
- `<agir>` : à chaque syllabe prononcée et à chaque dixième de seconde de silence — une \
dizaine de fois par seconde —, chaque participant est interrogé sur ce qu'il fait à cet \
instant, parmi une liste numérotée d'actions possibles (prendre la parole, lever ou baisser \
la main, s'interrompre, se mettre à réfléchir ou arrêter, demander un aparté ou y renoncer, \
ne rien faire). Le modèle ne répond pas vraiment : on lit la probabilité qu'il donne à \
chaque numéro — ce qu'il donne à une autre réponse qu'un numéro compte pour « ne rien \
faire » —, on la corrige par l'exposant de l'action (réglages), puis on tire l'action au \
hasard. Comme la question revient dix fois par seconde, une action à 5 % par question \
arrive en moyenne en deux secondes : « ne rien faire » doit avoir presque toute la \
probabilité, sauf au moment juste. Les coupures en boucle, les mains levées sans fin, les \
silences interminables viennent de là.
- `<parler>` : quand le participant a la parole, il écrit ce qu'il dit, par morceaux de \
quelques tokens ; sa réponse commence par les derniers mots du transcript, déjà écrits pour \
lui. Pendant qu'il parle, tous restent interrogés par `<agir>` : on peut le couper, il peut \
s'interrompre ; il garde la parole jusqu'à la fin de sa réplique.
- `<penser>` : quand il s'est mis à réfléchir, pendant un silence, il écrit sa pensée, \
que lui seul entend ; il ne parle pas pendant ce temps.

{forms}
Les libellés des actions sont des réglages ; la liste ne montre que les actions possibles \
à cet instant, et « ne rien faire » est toujours la première. Ces actions possibles sont \
fixées par le jeu, pas par le candidat :
- pendant sa propre réplique : ne rien faire (il continue), s'interrompre, et entre deux \
mots lever ou baisser la main, demander un aparté ou y renoncer ;
- pendant la réplique d'un autre : ne rien faire (il écoute), prendre la parole (il le \
coupe), et entre deux mots lever ou baisser la main, demander un aparté ou y renoncer ;
- dans un silence : ne rien faire, prendre la parole, se mettre à réfléchir ou arrêter, \
lever ou baisser la main, demander un aparté ou y renoncer (sauf au milieu d'un mot de sa \
pensée : ne rien faire, prendre la parole, réfléchir ou arrêter).
Lever la main n'est proposé que si elle est baissée, la baisser que si elle est levée ; \
l'aparté, aux joueurs seulement. Le candidat règle les libellés (un par action, et selon la \
situation pour « ne rien faire », « prendre la parole » et les gestes de la main), les \
exposants (un par action, le même dans toutes les situations, sauf « prendre la parole », \
qui en a un dans un silence et un en coupant) et les consignes. Ainsi « lever la main » \
est aussi proposé pendant sa propre réplique, avec son propre libellé \
(`lever_main_parle`) mais le même exposant qu'ailleurs.

## Ce qu'est un candidat

1. **Les consignes**, communes à tous les participants : trois sections, « Tronc commun », \
« Section joueur », « Section MJ ». Rien de propre à un participant ni à une partie. Elles \
expliquent au modèle sa situation, le transcript, les tâches, la conduite à la table, le \
rôle de joueur ou de MJ — avec les mots, la longueur et la manière que tu choisis.
2. **Les profils**, un par participant : Vera (la MJ), Yoko, Zorro, Xéna et Walter. Chacun \
dit au modèle qui il anime (son nom) et décrit ce participant à la table, jamais une partie \
(ni personnage, ni scénario). Le tempérament de chacun est fixé ; tu en écris le profil \
librement, dans ce cadre :
{briefs}
Tous les participants savent qu'ils sont des IA, comme toute la table ; leur profil ne leur \
prête aucune vie hors de la table. Écris les cinq profils, même si un joueur n'est pas de \
toutes les parties ; et des consignes qui valent pour une table de deux comme de cinq.
3. **Les réglages**, complets — chaque clé est obligatoire, aucune n'a de valeur par défaut :
```toml
{settings}
```

Mise en forme des textes : paragraphes séparés par une ligne vide ; listes avec « - » ; \
sous-titres avec « ### » ; extraits de transcript entre deux lignes « ``` ». Consignes et \
profils ensemble font au plus {texts_length} caractères. Hors de ces \
extraits, une ligne qui ne commence ni par « - » ni par « # » prolonge la précédente : pas \
de listes numérotées, pas de lignes « --- », pas de titres « ## ».

## L'évaluation

Chaque candidat joue une série de {count} parties de {duration} secondes de jeu, les mêmes \
pour tous les candidats et avec le même hasard ; chacune a son scénario et ses joueurs, \
autour de Vera :
{games}
D'un hasard à l'autre, une même partie varie beaucoup : à chaque génération, les candidats \
du haut du classement rejouent une série, avec un autre hasard, jusqu'à trois séries. Leurs \
notes portent sur toutes leurs parties (« impression 4 | 2 | 5 » : les trois parties d'une \
même table) ; celles d'un candidat qui n'a joué qu'une série sont plus incertaines.
Une partie dont le \
temps de calcul dépasse {limit} est arrêtée et jugée sur ce qu'elle montre : \
ce qui multiplie les appels au modèle — par exemple, des coupures en cascade — se paie. \
Un juge, le même modèle, lit le transcript avec les pensées ; il connaît le scénario et les \
tempéraments. Il note chaque critère de 1 à 5, ou « non évaluable », avec un rapport, \
et donne une impression d'ensemble : {overall}

Les critères, par axe :
{criteria}

Les candidats sont classés par impression d'ensemble (sa moyenne sur leurs parties), puis \
par la moyenne des quatre axes (chacun, la moyenne de ses critères).

## Ta réponse

Le candidat complet, dans ce format exact, chaque marqueur seul sur sa ligne, sans rien \
avant le premier ni après le dernier :
```
=== REGLAGES ===
Le TOML des sections {sections}.
=== TRONC COMMUN ===
=== SECTION JOUEUR ===
=== SECTION MJ ===
=== PROFIL VERA ===
=== PROFIL YOKO ===
=== PROFIL ZORRO ===
=== PROFIL XÉNA ===
=== PROFIL WALTER ===
=== INTENTION ===
Deux à cinq phrases, écrites une fois le candidat fini : ce que tu as changé par rapport \
aux candidats dont tu es parti, et ce que tu en attends.
=== FIN ===
```
chaque marqueur suivi du texte de sa partie, sans le titre de la section."""

ONE_BY_ONE_TAIL = """
## Déjà proposé à cette génération

{proposed}

## Ta tâche

Écris le candidat {name}, nouveau et complet. Tu peux partir d'un des candidats ci-dessus \
et le modifier, en combiner plusieurs, ou tenter autre chose. D'un candidat à l'autre d'une \
génération, varie les approches : certains affinent les meilleurs, d'autres tentent une \
idée neuve ; ne refais pas ce qui est déjà proposé. Fais des changements assez nets pour \
qu'ils se voient à l'évaluation, et dis dans l'intention, à la fin, lesquels, et ce que tu \
en attends."""

CONTEXT = """\
## Le carnet d'enseignements

{carnet}

## Les meilleurs candidats évalués

Du mieux classé au moins bien classé, parmi {total} candidats évalués.

{shown}
{contrast}"""

INTENTIONS_TAIL = """
## Ta tâche

Pour cette réponse-ci, pas de candidat : décide des {count} candidats de cette génération \
en écrivant leurs {count} intentions. Chacune sera réalisée par un autre appel, qui aura le \
même contexte que toi et la liste des intentions. Répartis-toi les \
pistes : certaines affinent les meilleurs, d'autres en combinent plusieurs, d'autres \
tentent une idée neuve ; pas deux fois la même. Pour chacune :
- « Part de » : les noms des candidats ci-dessus dont elle part, séparés par des virgules, \
ou « rien » pour une idée neuve ;
- « Changements » : précis et assez nets pour se voir à l'évaluation — quelles sections des \
consignes, quels profils, quels réglages, et comment ;
- « Attendu » : ce que tu en attends, sur quels critères.
Reste dans le cadre décrit plus haut : seulement les sections et les clés de réglages qui \
existent, chaque valeur dans ses bornes ({bounds}). Chaque rubrique tient en une ligne. \
Réponds dans ce format exact, sans rien autour :
=== INTENTION 1 ===
Part de : …
Changements : …
Attendu : …
=== INTENTION 2 ===
…
=== FIN ==="""

CANDIDATE_TAIL = """
## Les intentions de cette génération

{intentions}

## Ta tâche

Écris le candidat {name}, nouveau et complet, qui réalise l'intention {index} — les autres \
sont réalisées par d'autres : reste dans la tienne. Pars des candidats qu'elle nomme, \
recopie ce qui ne change pas et fais les changements qu'elle décrit, dans le cadre ; une \
intention qui ne part de rien porte sur les textes : pour les réglages qu'elle ne nomme pas, \
reprends ceux du candidat le mieux classé. Puis, \
dans la partie INTENTION, à la fin, dis en deux à cinq phrases ce que tu as fait (si tu \
t'es écarté de l'intention, par exemple pour respecter une borne, dis-le)."""

NOTEBOOK_USER = """\
## Le carnet d'enseignements actuel

{carnet}

## Les résultats de la génération {generation}

{results}

## Ta tâche

Récris le carnet d'enseignements de l'optimisation, d'après ces résultats : ce qui marche, \
ce qui ne marche pas — en citant les candidats qui le montrent —, et les pistes qui restent \
à essayer. Garde ce qui reste vrai, corrige ce que les résultats contredisent, fusionne les \
redites. Au plus {points} points, un par ligne, commençant par « - ». Réponds par le carnet \
seul."""

EMPTY_NOTEBOOK = "(vide : rien n'a encore été évalué)"

SYNTHESIS_SYSTEM = """\
Tu analyses les évaluations d'un candidat de réglages pour JIDAR, un logiciel de jeu de \
rôle où des IA jouent à l'oral et en direct : une maîtresse du jeu, Vera, et un à quatre \
joueurs. Le candidat a joué plusieurs courtes parties — des tables et des scénarios \
différents, parfois la même table avec un autre hasard — et un juge a écrit un rapport sur \
chacune. Ton travail : une synthèse de ces rapports, pour qui doit améliorer le candidat."""

SYNTHESIS_USER = """\
## Le candidat

Son intention : {intention}

## Ses parties

{games}

## Ta tâche

Écris la synthèse des rapports, en cinq à huit phrases : ce qui est constant d'une partie à \
l'autre — forces et défauts —, ce qui varie, et à quelles tables (le nombre et les \
tempéraments des joueurs, le scénario) ou d'un hasard à l'autre. Appuie-toi sur des \
exemples précis tirés des rapports. Ne propose pas de correction. Réponds par la synthèse \
seule, en un paragraphe."""
NOTEBOOK_POINTS = 20


def _number(value: float | None) -> str:
    return "non évalué" if value is None else f"{value:.1f}".replace(".", ",")


def players_text(players: Sequence[str]) -> str:
    """Des joueurs en clair : « Yoko, Zorro et Walter »."""
    names = list(players)
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} et {names[-1]}"


def limit_text(factor: float) -> str:
    """La borne en temps réel en clair : « sa durée — elle se joue en temps
    réel, comme avec des humains » ou « 2,5 fois sa durée »."""
    if factor == 1:
        return "sa durée — une table doit tenir le temps réel, comme avec des humains —"
    return f"{factor:g} fois sa durée".replace(".", ",")


def settings_doc(fixed: Fixed | None = None) -> str:
    """La description des réglages (`SETTINGS_DOC`) sans ceux que le cadre
    fixe : une clé fixée part avec les commentaires qui la précèdent, une
    section toute fixée part en entier."""
    free = free_keys(fixed)
    blocks: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in SETTINGS_DOC.split("\n"):
        found = re.fullmatch(r"\[(\w+)\]", line)
        if found:
            blocks.append((found.group(1), [line]))
        else:
            blocks[-1][1].append(line)
    out = []
    for section, lines in blocks:
        if section is not None and section not in free:
            continue
        pending: list[str] = []
        for line in lines:
            key = re.match(r"(\w+) = ", line)
            if key and section is not None and key.group(1) not in free[section]:
                pending = []  # la clé fixée, et les commentaires qui la décrivent
                continue
            if line.startswith("#") or not line.strip():
                pending.append(line)
                continue
            out += pending + [line]
            pending = []
        out += pending
    return "\n".join(out).strip("\n")


def forms_text(fixed: Fixed | None = None) -> str:
    """La question `<agir>` : ses deux formes, ou celle que le cadre fixe."""
    form = (fixed or {}).get("question", {}).get("forme")
    question = ("```\n" + QUESTION_FORM_EXAMPLE + "\n```")
    listed = ("```\n" + LIST_FORM_EXAMPLE + "\n```")
    match form:
        case "question":
            return ("La question `<agir>` : le transcript est clos par une balise, l'instant "
                    "présent est dit en clair :\n" + question)
        case "liste_etat":
            return "La question `<agir>` :\n" + listed
    return ("La question `<agir>` a deux formes (réglage `question.forme`). « liste_etat » :\n"
            + listed + "\n« question » : le transcript est clos par une balise, l'instant "
            "présent est dit en clair :\n" + question)


def task_text(games: Sequence[GameSpec], duration: float, factor: float,
              fixed: Fixed | None = None) -> str:
    """Le message système du générateur : la tâche, complète — sans les
    réglages que le cadre fixe (`fixed`)."""
    listed = "\n".join(f"- {game.scenario.stem}, avec {players_text(game.players)}"
                        for game in games)
    criteria = "\n".join(
        f"- {name} ({axis}) :\n" + "\n".join(f"  - {c.key} — {c.text}" for c in CRITERIA
                                             if c.axis == axis)
        for axis, name in AXES.items())
    sections = ", ".join(f"[{section}]" for section in free_keys(fixed))
    return TASK.format(transcript=TRANSCRIPT_EXAMPLE, forms=forms_text(fixed),
                       briefs=briefs_text(), sections=sections,
                       settings=settings_doc(fixed), count=len(games), games=listed,
                       duration=f"{duration:.0f}",
                       limit=limit_text(factor), overall=OVERALL,
                       texts_length=f"{TEXTS_LENGTH:,}".replace(",", " "),
                       criteria=criteria)


def candidate_text(candidate: Candidate) -> str:
    """Un candidat dans le format de la réponse du générateur."""
    parts = [("REGLAGES", dump_toml(candidate.settings))]
    parts += [(key.upper(), candidate.consignes[key]) for key in CONSIGNES_SECTIONS]
    parts += [(f"PROFIL {key.upper()}", candidate.profils[key]) for key in PROFILE_NAMES]
    parts += [("INTENTION", candidate.intention)]
    return "\n".join(f"=== {marker} ===\n{text.strip()}" for marker, text in parts) \
        + "\n=== FIN ==="


def evaluation_text(evaluation: Evaluation, duration: float,
                    synthesis: str | None = None) -> str:
    """Les notes et les rapports d'un candidat évalué : ses notes sur toutes
    ses parties, puis, par composition, l'impression de chaque partie ; et la
    synthèse des rapports s'il y en a une, sinon le rapport d'une partie par
    composition (la première jugée)."""
    axes = " ; ".join(f"{key} {_number(value)}" for key, value in evaluation.axes().items())
    means = " ; ".join(f"{key} {_number(value)}" for key, value in evaluation.means().items())
    count = len(evaluation.judged())
    lines = [f"Notes par axe, sur {count} partie{'s' if count > 1 else ''} jugée"
             f"{'s' if count > 1 else ''} : {axes} — "
             f"impression d'ensemble {_number(evaluation.overall())}",
             f"Notes par critère : {means}", "Parties :"]
    groups: dict[str, list] = {}
    for game in evaluation.games:
        groups.setdefault(game.key, []).append(game)
    for games in groups.values():
        first = games[0]
        where = f"{first.scenario.removesuffix('.md')}, avec {players_text(first.players)}"
        notes = []
        for game in games:
            if game.verdict.error:
                notes.append(f"non jugée ({game.verdict.error})")
            else:
                stopped = (f", arrêtée à {game.game_seconds:.0f} s de jeu sur {duration:.0f}, "
                           f"trop lente" if game.stopped else "")
                notes.append(f"{_number(game.verdict.overall)}{stopped}")
        judged = [game for game in games if not game.verdict.error]
        report = (f" — rapport : {one_line(judged[0].verdict.report)}"
                  if judged and not synthesis else "")
        lines.append(f"- {where} : impression {' | '.join(notes)}{report}")
    if synthesis:
        lines.append(f"Synthèse des rapports de ses parties : {synthesis}")
    return "\n".join(lines)


def judged_count(evaluation: Evaluation) -> int:
    """Le nombre de parties jugées : ce que couvre une synthèse."""
    return sum(1 for game in evaluation.games if not game.verdict.error)


def one_line(report: str) -> str:
    """Un rapport du juge sur une ligne : ses paragraphes (un par axe, chacun
    ouvert par son intitulé, conception 9.3) mis bout à bout."""
    return " ".join(report.split())


def synthesis_text(candidate: Candidate, evaluation: Evaluation, duration: float) -> str:
    """Le message utilisateur de la synthèse des rapports d'un candidat."""
    blocks = []
    for game in evaluation.games:
        if game.verdict.error:
            continue
        stopped = (f", arrêtée à {game.game_seconds:.0f} s de jeu sur {duration:.0f}"
                   if game.stopped else "")
        blocks.append(f"- {game.scenario.removesuffix('.md')}, avec "
                      f"{players_text(game.players)}, hasard n° {game.seed}{stopped} — "
                      f"impression {_number(game.verdict.overall)} : "
                      f"{one_line(game.verdict.report)}")
    return SYNTHESIS_USER.format(intention=candidate.intention, games="\n".join(blocks))


def parse_synthesis(answer: str) -> str:
    """La synthèse : la réponse, en un paragraphe ; `ValueError` si elle est
    vide."""
    text = " ".join(answer.split())
    if len(text) < 40:
        raise ValueError("synthèse vide ou trop courte")
    return text


@dataclass
class Shown:
    """Un candidat montré au générateur : lui, son évaluation, son rang, et la
    synthèse des rapports de ses parties s'il y en a une."""

    candidate: Candidate
    evaluation: Evaluation
    rank: int
    synthesis: str | None = None


def _shown_text(item: Shown, duration: float) -> str:
    c = item.candidate
    return (f"### {c.name} — rang {item.rank}, génération {c.generation}\n\n"
            f"{evaluation_text(item.evaluation, duration, item.synthesis)}\n\n"
            f"Son texte complet :\n\n{candidate_text(c)}")


def user_text(name: str, carnet: str, shown: Sequence[Shown], total: int,
              proposed: Sequence[Candidate], duration: float,
              contrast: Sequence[Shown] = ()) -> str:
    """Le message utilisateur du générateur quand les candidats s'écrivent un à
    un (le repli, faute d'intentions) : le contexte commun, ce qui est déjà
    proposé à cette génération, et la tâche d'écrire le candidat `name`."""
    done = "\n".join(f"- {c.name} : {c.intention}" for c in proposed) or "(rien encore)"
    return (context_text(carnet, shown, total, duration, contrast)
            + ONE_BY_ONE_TAIL.format(proposed=done, name=name))


def context_text(carnet: str, shown: Sequence[Shown], total: int, duration: float,
                 contrast: Sequence[Shown] = ()) -> str:
    """Le début du message utilisateur, commun à l'appel « intentions » et aux
    appels « candidat » d'une génération (le serveur ne le calcule qu'une
    fois) : le carnet, les meilleurs candidats, les mal classés."""
    against = ""
    if contrast:
        against = ("\n## Pour contraste : mal classés\n\nCe qui ne marche pas apprend autant "
                   "que ce qui marche.\n\n"
                   + "\n\n".join(_shown_text(item, duration) for item in contrast) + "\n")
    blocks = "\n\n".join(_shown_text(item, duration) for item in shown) or "(aucun)"
    return CONTEXT.format(carnet=carnet.strip() or EMPTY_NOTEBOOK, total=total, shown=blocks,
                          contrast=against)


@dataclass(frozen=True)
class Intention:
    """L'intention d'un candidat à écrire : les candidats dont elle part (vide :
    une idée neuve), ses changements, ce qu'on en attend."""

    bases: tuple[str, ...]
    changes: str
    expected: str

    def text(self) -> str:
        start = ", ".join(self.bases) if self.bases else "rien (une idée neuve)"
        return f"Part de : {start}. Changements : {self.changes} Attendu : {self.expected}"

    def to_json(self) -> dict[str, Any]:
        return {"part_de": list(self.bases), "changements": self.changes,
                "attendu": self.expected}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Intention":
        return cls(tuple(data["part_de"]), data["changements"], data["attendu"])


def intentions_pattern(count: int) -> str:
    """L'expression régulière que suit la réponse de l'appel « intentions »,
    imposée au modèle : `count` blocs numérotés, chacun ses trois rubriques
    d'une ligne, puis la fin."""
    line = r"[^\n]+\n"
    blocks = "".join(rf"=== INTENTION {n} ===\nPart de : {line}Changements : {line}"
                     rf"Attendu : {line}" for n in range(1, count + 1))
    return blocks + r"=== FIN ===(\n)?"


_INTENTION = re.compile(r"=== INTENTION (\d+) ===\nPart de : (.+)\nChangements : (.+)\n"
                        r"Attendu : (.+)\n")
_NEW = ("rien", "aucun", "aucune", "néant")


def parse_intentions(answer: str, count: int, known: Sequence[str]) -> list[Intention]:
    """Les intentions écrites par le modèle ; `ValueError` s'il n'y en a pas
    `count`, numérotées dans l'ordre, ou si l'une part d'un candidat inconnu."""
    found = _INTENTION.findall(answer)
    if [int(n) for n, *_ in found] != list(range(1, count + 1)):
        raise ValueError(f"il faut les intentions 1 à {count}, dans l'ordre")
    out = []
    for n, start, changes, expected in found:
        names = [s.strip(" .«»\"'") for s in re.split(r"[,;]| et ", start)]
        names = [s for s in names if s]
        if len(names) == 1 and _key(names[0]).lower() in _NEW or not names:
            names = []
        unknown = [s for s in names if s not in known]
        if unknown:
            raise ValueError(f"intention {n} : candidats inconnus {unknown} (connus : "
                             f"{list(known)})")
        out.append(Intention(tuple(names), " ".join(changes.split()),
                             " ".join(expected.split())))
    return out


def plan(
    ask: Callable[[str, str], str],
    task: str,
    user: str,
    count: int,
    known: Sequence[str],
    attempts: int = 3,
) -> tuple[list[Intention] | None, list[str]]:
    """Les `count` intentions d'une génération, demandées au générateur ; une
    réponse fautive est redemandée, l'erreur à la fin. Rend les intentions
    (None après `attempts` échecs) et les erreurs rencontrées."""
    errors: list[str] = []
    for _ in range(attempts):
        prompt = user if not errors else (
            f"{user}\n\n(Ta réponse précédente a été refusée : {errors[-1]}. Récris les "
            f"{count} intentions, dans le format demandé.)")
        try:
            return parse_intentions(ask(task, prompt), count, known), errors
        except ServerUnreachable:
            raise
        except (ValueError, SGLangError) as problem:
            errors.append(str(problem))
    return None, errors


def bounds_text(fixed: Fixed | None = None) -> str:
    """Les bornes des réglages numériques laissés au générateur, en clair :
    « exposants de 0.001 à 1, … »."""
    free = free_keys(fixed)
    exponents = {v for (section, _), v in BOUNDS.items() if section == "exposants"}
    [(low, high)] = exponents
    listed = [f"exposants de {low:g} à {high:g}"] + [
        f"{key} de {low:g} à {high:g}" for (section, key), (low, high) in BOUNDS.items()
        if section != "exposants" and key in free.get(section, ())]
    return ", ".join(listed)


def intentions_text(context: str, count: int, fixed: Fixed | None = None) -> str:
    """Le message utilisateur de l'appel « intentions »."""
    return context + INTENTIONS_TAIL.format(count=count, bounds=bounds_text(fixed))


def candidate_request(context: str, name: str, index: int,
                      intentions: Sequence[Intention]) -> str:
    """Le message utilisateur de l'appel « candidat » qui réalise l'intention
    `index` (à partir de 1)."""
    listed = "\n".join(f"{n}. {intention.text()}"
                        for n, intention in enumerate(intentions, start=1))
    return context + CANDIDATE_TAIL.format(intentions=listed, name=name, index=index)


def _key(marker: str) -> str:
    """Un marqueur sans accents, en majuscules, espaces réduits."""
    plain = unicodedata.normalize("NFKD", marker)
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch))
    return " ".join(plain.upper().split())


#: Une ligne de texte libre : vide, ou qui ne commence pas par « = » (elle
#: serait prise pour un marqueur).
_TEXT_LINE = r"([^=\n][^\n]*)?\n"
_NUMBER = r"[0-9]+(\.[0-9]+)?"
_INTEGER = r"[0-9]+"
_INTEGER_KEYS = {("question", "unites_prefill"), ("tirage", "top_k"),
                 ("generation", "tokens_par_segment"), ("generation", "tokens_par_pensee")}


def _value_pattern(section: str, key: str) -> str:
    match section:
        case "libelles":
            text = r'([^"\\\n{}]|\{autre\})' if key in OTHER_LABELS else r'[^"\\\n{}]'
            return f'"{text}+"'
        case "question" if key == "forme":
            return '"(' + "|".join(FORMS) + ')"'
        case _:
            return _INTEGER if (section, key) in _INTEGER_KEYS else _NUMBER


def answer_pattern(fixed: Fixed | None = None) -> str:
    """L'expression régulière que suit la réponse du générateur, imposée au
    modèle (contrainte de génération) : les marqueurs dans l'ordre ; les
    réglages, sections et clés exactes, chaque valeur dans sa forme (texte
    entre guillemets, `{autre}` seulement où il a un sens, entier, nombre,
    forme de la question) ; ailleurs du texte libre, dont aucune ligne ne
    commence par « = ». Les bornes et le reste du cadre se vérifient après
    (`parse`). Les réglages que le cadre fixe n'y sont pas."""
    text = rf"(\n)*[^=\n][^\n]*\n({_TEXT_LINE})*"
    settings = "".join(
        rf"(\n)*\[{section}\]\n"
        + "".join(rf"{key} = {_value_pattern(section, key)}\n" for key in keys)
        for section, keys in free_keys(fixed).items()) + r"(\n)*"
    parts = []
    for marker in MARKERS:
        head = rf"=== {marker} ===\n"  # lettres et espaces : rien à échapper
        match marker:
            case "FIN":
                parts.append(f"=== {marker} ===(\\n)?")
            case "REGLAGES":
                parts.append(head + settings)
            case _:
                parts.append(head + text)
    return "".join(parts)


_MARKER = re.compile(r"^[ \t]*={3,}[ \t]*(.+?)[ \t]*={3,}[ \t]*$", re.M)


def _unfence(text: str) -> str:
    """Le texte sans la clôture « ``` » qui l'entoure, s'il en a une."""
    found = re.fullmatch(r"\s*```[a-z]*\n(.*?)\n```\s*", text, re.S)
    return found.group(1) if found else text


def frame_problems(settings: dict[str, Any], fixed: Fixed | None = None) -> list[str]:
    """Ce qui sort du cadre de l'optimisation dans des réglages écrits par le
    générateur — ceux que le cadre ne fixe pas : sections et clés, types,
    bornes, libellés."""
    problems = []
    free = free_keys(fixed)
    if set(settings) != set(free):
        return [f"il faut exactement les sections {list(free)}, "
                f"pas {list(settings)}"]
    for section, keys in free.items():
        found = settings[section]
        if not isinstance(found, dict) or set(found) != set(keys):
            got = list(found) if isinstance(found, dict) else found
            problems.append(f"[{section}] : il faut exactement les clés {list(keys)}, "
                            f"pas {got}")
    if problems:
        return problems
    for (section, key), (low, high) in BOUNDS.items():
        if key not in free.get(section, ()):
            continue
        value = settings[section][key]
        if isinstance(value, bool) or not isinstance(value, int | float):
            problems.append(f"{section}.{key} : un nombre attendu, pas {value!r}")
        elif not low <= value <= high:
            problems.append(f"{section}.{key} = {value} : hors de [{low}, {high}]")
    for section, key in _INTEGER_KEYS:
        if key in free.get(section, ()) and not isinstance(settings[section][key], int):
            problems.append(f"{section}.{key} : un entier attendu")
    if "forme" in free.get("question", ()) and settings["question"]["forme"] not in FORMS:
        problems.append(f"question.forme : {list(FORMS)} attendu")
    for key, text in settings.get("libelles", {}).items():
        if not isinstance(text, str) or not text.strip():
            problems.append(f"libelles.{key} : un texte non vide attendu")
            continue
        if len(text) > LABEL_LENGTH:
            problems.append(f"libelles.{key} : plus de {LABEL_LENGTH} caractères")
        rest = text.replace("{autre}", "") if key in OTHER_LABELS else text
        if "{" in rest or "}" in rest or "\n" in text:
            problems.append(f"libelles.{key} : accolades ou saut de ligne interdits"
                            + ("" if key in OTHER_LABELS else " ({autre} n'a pas de sens ici)"))
    return problems


def repair_keys(settings: dict[str, Any], fixed: Fixed | None = None) -> list[str]:
    """Corrige sur place les noms de sections et de clés des réglages mal
    orthographiés — Gemma écrit souvent « annull_aparte » ou « annuel_aparte »
    pour `annuler_aparte` (essai7) : un nom inconnu proche d'un seul nom
    attendu et absent prend sa place. Rend les corrections faites."""
    notes = []
    free = free_keys(fixed)

    def closest(name: str, missing: list[str]) -> str | None:
        found = difflib.get_close_matches(name, missing, n=2, cutoff=0.75)
        return found[0] if len(found) == 1 else None

    for wrong in [s for s in settings if s not in free]:
        right = closest(wrong, [s for s in free if s not in settings])
        if right is not None:
            settings[right] = settings.pop(wrong)
            notes.append(f"[{wrong}] → [{right}]")
    for section, keys in free.items():
        found = settings.get(section)
        if not isinstance(found, dict):
            continue
        for wrong in [k for k in found if k not in keys]:
            right = closest(wrong, [k for k in keys if k not in found])
            if right is not None:
                found[right] = found.pop(wrong)
                notes.append(f"{section}.{wrong} → {section}.{right}")
    return notes


def parse(answer: str, name: str, parents: list[str], generation: int,
          notes: list[str] | None = None, fixed: Fixed | None = None) -> Candidate:
    """Le candidat écrit par le générateur ; `ValueError` si la réponse sort
    du format ou du cadre. Les noms de réglages mal orthographiés sont
    corrigés (`repair_keys`), les corrections ajoutées à `notes`. Les
    réglages que le cadre fixe (`fixed`) s'ajoutent à ceux écrits."""
    found = list(_MARKER.finditer(answer))
    parts: dict[str, str] = {}
    for here, after in zip(found, [*found[1:], None]):
        key = _key(here.group(1))
        end = after.start() if after else len(answer)
        if key in parts:
            raise ValueError(f"marqueur en double : === {key} ===")
        parts[key] = answer[here.end():end].strip()
    expected = [_key(m) for m in MARKERS]
    missing = [m for m in expected if m not in parts]
    if missing:
        hint = " (réponse inachevée ?)" if "FIN" in missing else ""
        raise ValueError(f"marqueurs absents : {missing}{hint}")
    extra = [m for m in parts if m not in expected]
    if extra:
        raise ValueError(f"marqueurs inconnus : {extra}")
    empty = [m for m in expected[:-1] if not parts[m]]
    if empty:
        raise ValueError(f"parties vides : {empty}")
    try:
        settings = tomllib.loads(_unfence(parts["REGLAGES"]))
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"réglages : TOML invalide : {error}") from None
    repaired = repair_keys(settings, fixed)
    if notes is not None:
        notes.extend(repaired)
    problems = frame_problems(settings, fixed)
    if problems:
        raise ValueError("réglages : " + " ; ".join(problems))
    consignes = {key: parts[_key(key)] for key in CONSIGNES_SECTIONS}
    profils = {key: parts[_key(f"PROFIL {key}")] for key in PROFILE_NAMES}
    length = sum(map(len, consignes.values())) + sum(map(len, profils.values()))
    if length > TEXTS_LENGTH:
        raise ValueError(f"consignes et profils trop longs : {length} caractères, "
                         f"{TEXTS_LENGTH} au plus")
    for key, text in profils.items():
        if _key(key) not in _key(text):
            raise ValueError(f"le profil de {key} ne dit pas son nom")
    return Candidate(name, " ".join(parts["INTENTION"].split()), consignes, profils,
                     with_fixed(settings, fixed), list(parents), generation)


def generate(
    ask: Callable[[str, str], str],
    task: str,
    user: str,
    name: str,
    parents: list[str],
    generation: int,
    folder: Path,
    fiche: Path,
    attempts: int = 2,
    fixed: Fixed | None = None,
) -> tuple[Candidate | None, list[str]]:
    """Un candidat écrit par le générateur, validé — écrit dans `folder` et
    chargé avec la fiche du modèle — ; une réponse fautive est redemandée,
    l'erreur à la fin. Rend le candidat (None après `attempts` échecs) et les
    erreurs rencontrées, suivies des noms de réglages corrigés (préfixés de
    `REPAIRED`). `fixed` : les réglages que le cadre fixe, ajoutés au
    candidat."""
    errors: list[str] = []
    for _ in range(attempts):
        prompt = user if not errors else (
            f"{user}\n\n(Ta réponse précédente a été refusée : {errors[-1]}. Récris le "
            f"candidat en entier, dans le format demandé.)")
        try:
            repaired: list[str] = []
            candidate = parse(ask(task, prompt), name, parents, generation, repaired, fixed)
            candidate.write(folder)
            check(folder, fiche)
            errors += [f"{REPAIRED} {note}" for note in repaired]
            return candidate, errors
        except ServerUnreachable:
            raise
        except (ValueError, SGLangError) as problem:  # une réponse fautive, ou refusée
            errors.append(str(problem))
    return None, errors


def notebook_text(generation: int, results: Sequence[tuple[Candidate, Evaluation, int]],
                  carnet: str, duration: float, points: int = NOTEBOOK_POINTS) -> str:
    """Le message utilisateur de la mise à jour du carnet : chaque candidat de
    la génération, son intention, ses parents, son rang, ses notes."""
    blocks = []
    for candidate, evaluation, rank in results:
        parents = ", ".join(candidate.parents) or "aucun"
        blocks.append(f"### {candidate.name} — rang {rank} (parents : {parents})\n\n"
                      f"Intention : {candidate.intention}\n\n"
                      f"{evaluation_text(evaluation, duration)}")
    return NOTEBOOK_USER.format(carnet=carnet.strip() or EMPTY_NOTEBOOK, generation=generation,
                                results="\n\n".join(blocks), points=points)


def parse_notebook(answer: str, points: int = NOTEBOOK_POINTS) -> str:
    """Le carnet récrit : ses lignes « - », au plus `points` ; `ValueError`
    s'il n'y en a aucune."""
    lines = [line.strip() for line in answer.split("\n") if line.strip().startswith("- ")]
    if not lines:
        raise ValueError("carnet sans aucun point « - »")
    return "\n".join(lines[:points])

