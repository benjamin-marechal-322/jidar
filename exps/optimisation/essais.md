# Les essais d'optimisation

Un court historique des essais lancés avec `optimiser.py` : le code de
chacun, la commande, l'objectif et le résultat. Les résultats bruts sont
dans `resultats/<essai>/` (non commités) : `config.json`, `journal.txt` et,
une fois la première génération finie, `resume.md` (le classement) et
`carnet.md`. Les heures sont celles de Paris ; les commits cités sont ceux
qui précèdent l'essai ou tombent pendant celui-ci.

Depuis l'essai 11, l'optimiseur prend un seul argument, le fichier des
paramètres de l'essai, commité dans `essais/` : ce fichier est la commande
exacte. Pour les essais 1 à 7, la commande est reconstituée d'après `config.json`
et `journal.txt`, sauf pour les essais 2 à 4, dont la sortie de la console
est gardée. Jusqu'à l'essai 8, les candidats jouent et jugent avec le même
modèle, Gemma 4 26B A4B (NVFP4) ; à partir de l'essai 9, Qwen3.8-27B
(W4A16) juge.

Les neuf départs des essais 1 à 7 : six dossiers de `depart/` (conteur,
exemples, minimaliste, pense-bête, règlement, routier) et trois fichiers de
réglages de `data/reglages/` (defaut, essai-c15, variante-ben01).

## Essais 1 à 4 — 29 novembre : le serveur ne tient pas

**Code.** La boucle d'optimisation (3db81bb, 29 novembre 5 h) : parties de
120 s sur trois scénarios, borne en temps réel à deux fois la durée, juge
Gemma. Entre l'essai 1 et l'essai 3 : un segment fait de blancs seuls n'est
plus une erreur (08abc14), et un serveur injoignable arrête proprement la
boucle, qui rejoue les parties en échec à la reprise (4a67e5e).

**Commande.**

```
uv run python exps/optimisation/optimiser.py --dossier exps/optimisation/resultats/essai1
```

(`essai2`, `essai3`, `essai4` pour les suivants.)

**Objectif.** Premier lancement de la boucle : vérifier qu'elle tourne.

**Résultat.** Aucun candidat n'a été évalué.

- **Essai 1** (15 h 43, puis 21 h 15) : au premier lancement, toutes les
  parties échouent aussitôt, sur une erreur de segment vide puis serveur
  injoignable ; au second, le serveur tombe au bout d'un quart d'heure.
- **Essai 2** (21 h 57) : interrompu au bout de deux minutes.
- **Essai 3** (22 h 10) : le serveur tombe après environ deux minutes de
  jeu, mais l'arrêt propre fonctionne.
- **Essai 4** (23 h 56 → 0 h 41) : les corrections passent, la reprise
  marche, mais le serveur ralentit (257 s, puis 558 s, puis 848 s de temps
  réel pour 48 à 84 s de jeu), puis tombe.

Ces chutes ont lancé l'expérience `exps/limites_sglang/`, menée la nuit du
29 au 30 novembre.

## Essai 5 — 30 novembre, 17 h 10 → 18 h 29 : la cause des chutes

**Code.**

- Parties de deux à cinq participants : quatre parties par candidat, de
  quatre joueurs à un seul, avec la borne en temps réel vérifiée à chaque
  événement (22f50f0).
- 90 s de jeu, borne à quatre fois la durée.
- Couper la parole à l'exposant 0,01 pour tous les départs (a89c090).
- Télémétrie de la carte et du serveur (6804d8b).

**Commande.**

```
uv run python exps/optimisation/optimiser.py --dossier exps/optimisation/resultats/essai5
```

**Objectif.** Rejouer sous télémétrie pour voir ce qui tue le serveur.

**Résultat.** Le serveur ne mourait pas : c'est le client qui saturait les
ports de Windows, avec une connexion TCP par requête, 150 à 190 par seconde.
Corrigé pendant l'essai : une connexion neuve par requête, fermée par une
réinitialisation (c827cf6). L'essai a aussi montré un débordement de la
mémoire de la carte dans la mémoire partagée de Windows (précalcul six fois
plus lent), d'où `--mem-fraction-static` passé de 0,88 à 0,84. Lancé trois
fois, puis interrompu : aucun classement.

## Essai 6 — 30 novembre, 18 h 38 → 19 h 55 : la boucle tourne

**Code.** Le client corrigé ; les réponses brutes du juge gardées avec les
parties (9940a6d) ; s'interrompre à l'exposant 0,03 pour tous les départs
(527b289).

**Commande.**

```
uv run python exps/optimisation/optimiser.py --dossier exps/optimisation/resultats/essai6
```

**Objectif.** Premier essai complet du départ et d'une génération.

**Résultat.**

- La boucle tourne : une partie bien réglée se joue en 0,5 à 0,8 fois sa
  durée.
- 15 candidats évalués : les 9 départs et une partie de la génération 1.
- En tête : g00-routier et g00-exemples (impression 3,25), puis
  g00-pense-bete (2,50).
- Interrompu : en 90 s, on ne voyait guère que l'accueil.

## Essai 7 — 30 novembre, 21 h 53 → 1er décembre, 16 h 15 : huit générations

**Code, avant le lancement :**

- 150 s de jeu, borne en temps réel égale à la durée ; six meilleurs et un
  mal classé montrés au générateur (2d33950) ;
- les meilleurs rejouent une série par génération, jusqu'à trois (2c21f0a) ;
- une synthèse des rapports de chaque candidat (681af69) ;
- une réponse hors des numéros vaut « ne rien faire » (18c681a).

**Code, pendant l'essai** (relancé neuf fois pour reprendre) :

- la réponse du générateur contrainte par une expression régulière
  (d77e4f9) ;
- la génération en deux temps, intentions puis candidats en parallèle
  (a1d1072, ca304f5, c1aefc9) ;
- les actions possibles par situation, fixées par le jeu (aed561d).

**Commande.**

```
uv run python exps/optimisation/optimiser.py --dossier exps/optimisation/resultats/essai7 --generations 8
```

**Objectif.** Une vraie optimisation, sur la nuit.

**Résultat.** 53 candidats. En tête, selon Gemma : g08-03 (4,38),
g05-04 et g06-05 (4,17). Gemma juge mal :

- il note 5 presque partout ;
- il reproche la coupure de la partie ;
- la MJ levait et baissait la main au milieu de ses phrases, d'où un libellé
  à part pour les gestes de la main quand on a la parole (ab310e7, spec
  III.2).

## Rejugements d'essai7 — 1er décembre, 17 h 01 → 23 h 35

**Code.** Le juge averti que la partie est coupée à durée fixe (dfc638b) ;
`rejuger.py` : rejuger les parties enregistrées sans les rejouer,
la vue du juge arrêtée au présent (73943fa) ; les seuls prétendants
(fbbca65) ; un autre modèle comme juge (86e93c3).

**Commandes**, du type :

```
uv run python exps/optimisation/rejuger.py --source exps/optimisation/resultats/essai7 --dossier exps/optimisation/resultats/essai7-rejuge
```

(avec `--fiche data/modeles/qwen3.8-27b-int4.toml` pour Qwen ; `--rapports 3`
pour les deux derniers).

**Objectif.** Trouver un juge qui discrimine, et mesurer son bruit, sur les
mêmes parties : 13 prétendants, environ 130 parties.

**Résultat.**

| Dossier | Juge | Ce qui change | En tête |
| --- | --- | --- | --- |
| essai7-rejuge | Gemma | averti de la coupure | g05-03, 4,92 |
| essai7-rejuge2 | Gemma | échelle calibrée (efd0710) | g07-02, 4,67 |
| essai7-qwen, -qwen2 | Qwen | notes tirées, deux fois | 4,25 et 4,08 |
| essai7-qwenp1, -qwenp2 | Qwen | notes lues en probabilités (74a4d56, 0c109e5) | 4,31 et 4,23 |
| essai7-qwen3a, -qwen3b | Qwen | trois rapports par partie (94653ee) | 3,97 et 4,06 |

- Gemma, même calibré, sature : 5 dans 75 à 98 % des parties aux critères
  du MJ, de la langue et des profils. Qwen donne 5 dans 40 à 66 % des
  parties, et ses rapports relèvent des fautes que Gemma laisse passer.
- Bruit de Qwen par jugement : 0,49 en tirant les notes, 0,52 en les lisant
  en probabilités (pas de gain), 0,28 avec trois rapports moyennés.
- D'où le choix d'un modèle qui joue et d'un autre qui juge (conception 9.7).

## Essai 8 — 1er décembre, 17 h 57 → 18 h 28 : 300 s, interrompu

**Code.** Le juge à l'échelle calibrée ; le classement par impression
d'ensemble, puis par axes, puis par front de Pareto (7fd1ec0) ; `--carnet`
pour reprendre un carnet, un départ g00 qui garde son nom (e34bcc0).

**Commande.**

```
uv run python exps/optimisation/optimiser.py --dossier exps/optimisation/resultats/essai8 --duree 300 --generations 6 --carnet exps/optimisation/resultats/essai7/carnet.md --depart <les six premiers d'essai7-rejuge2 : g07-02, g05-04, g05-03, g04-03, g08-04, g08-03> exps/optimisation/depart/pense-bete
```

**Objectif.** Des parties deux fois plus longues, pour révéler d'autres
comportements.

**Résultat.** Interrompu après une dizaine de parties (impressions de 4 et
5), pour essayer Qwen comme juge : voir les rejugements ci-dessus.

## Essai 9 — 2 décembre, 16 h 17 → 3 décembre, 7 h 31 : Qwen juge

**Code.**

- Plusieurs rapports par partie, probabilités moyennées (94653ee).
- Un modèle joue et un autre juge, l'optimiseur pilote les serveurs Docker
  (7e90a83, 2135704) ; les rejeux joués et jugés avant l'écriture des
  candidats (decc8c3).
- La télémétrie tenue par l'optimiseur (f258971).

**Commande.**

```
uv run python exps/optimisation/optimiser.py --dossier exps/optimisation/resultats/essai9 --duree 300 --generations 6 --series 5 --juge data/modeles/qwen3.8-27b-int4.toml --serveurs exps/optimisation/serveurs.toml --carnet exps/optimisation/resultats/essai7/carnet.md --depart exps/optimisation/resultats/essai7/candidats/g06-06 exps/optimisation/resultats/essai7/candidats/g04-03 exps/optimisation/resultats/essai7/candidats/g07-02 exps/optimisation/resultats/essai7/candidats/g08-04 exps/optimisation/resultats/essai7/candidats/g05-04 exps/optimisation/resultats/essai7/candidats/g06-05 exps/optimisation/depart/pense-bete
```

**Objectif.** Une optimisation de 300 s jugée par Qwen, trois rapports par
partie, avec deux modèles qui se relaient sur la carte.

**Résultat.**

- 15 h sans surveillance, 32 changements de serveur, aucun incident.
- Pas de progrès sur les départs : en tête g00-g04-03 (3,79, 20 parties),
  puis g01-05 (3,70), g05-02 (3,68), g00-g06-06 (3,68). Les écarts entre
  les premiers sont dans le bruit (environ 0,17 sur 20 parties).
- 8 candidats sur 36 sont catastrophiques : libellés de « ne rien faire »
  changés, s'interrompre à 0,05, forme `liste_etat`, exposants copiés à 1
  depuis l'exemple du générateur. Pour la génération 4, l'impression
  moyenne de la première série tombe à 1,85.
- Le journal du serveur fait 1,2 Go dans la télémétrie.

## Essai 10 — 3 décembre, 15 h 58 → 18 h 40 : 600 s, abandonné

**Code.**

- Une intention « rien » garde les réglages du mieux classé ; l'exemple
  d'exposants du générateur montre « … » (332ecdc).
- La forme de la question, le tirage (température 1, top_k 64, top_p 0,95)
  et les tokens par morceau (16) sont fixés par le cadre et cachés au
  générateur (ce1ed8d).
- Le journal du serveur filtré dans la télémétrie (8fe929f).
- Le juge (83eb81e) :
  - un rapport par axe, puis un sur l'impression d'ensemble ;
  - dix rapports par partie ;
  - plus rien du calcul : ni la durée demandée, ni l'arrêt d'une partie
    trop lente.

**Commande.**

```
uv run python exps/optimisation/optimiser.py --dossier exps/optimisation/resultats/essai10 --duree 600 --generations 4 --series 5 --juge data/modeles/qwen3.8-27b-int4.toml --serveurs exps/optimisation/serveurs.toml --carnet exps/optimisation/resultats/carnet-depart-essai10.md --depart exps/optimisation/resultats/essai9/candidats/g00-g04-03 exps/optimisation/resultats/essai9/candidats/g01-05 exps/optimisation/resultats/essai9/candidats/g00-g06-06
```

Le carnet de départ est celui d'essai9, sans ses trois lignes sur des
réglages désormais fixés (forme, segments, température). Les trois
candidats de départ sont les plus différents des six premiers d'essai9,
qui sont presque identiques (consignes semblables à 92–97 %, profils à
99 %).

**Objectif.** Des parties deux fois plus longues encore (10 minutes),
étape vers des parties qui approchent les 30 000 tokens. Durée prévue :
environ 28 h.

**Résultat.** Abandonné pendant la génération 1, à cause d'un défaut du
juge. La contrainte laissait jusqu'à cinq paragraphes avant « Notes : », et
Qwen les gaspillait en titres (« **Rapport d'évaluation** », « **Les tours
de parole** ») et en lignes blanches. Sur 240 rapports, 201 n'avaient qu'un
seul paragraphe de contenu, presque toujours sur les tours de parole, et 6
n'en avaient aucun : les autres notes étaient lues après un rapport qui
n'en parlait pas. Corrigé ensuite : les intitulés des cinq paragraphes sont
imposés par la contrainte. Ce que l'essai a montré malgré tout :

- une partie de 600 s se joue en 230 à 410 s ; une sur 24 a dépassé la
  borne (463 s de jeu en 600 s) ;
- juger 12 parties à 10 rapports prend environ 4 minutes, bien moins que
  prévu (le serveur de Qwen ne fait tourner que 12 requêtes à la fois) ;
- le journal du serveur filtré : moins de 1 Mo en 1 h 40.

**Rejugé** (`essai10-rejuge`, 3 décembre au soir, pour vérifier la
correction) :

```
uv run python exps/optimisation/rejuger.py --source exps/optimisation/resultats/essai10 --dossier exps/optimisation/resultats/essai10-rejuge --serveurs exps/optimisation/serveurs.toml
```

- Les 240 rapports ont leurs cinq paragraphes de contenu (335 à 697 mots,
  490 en médiane). Les 24 parties ont été jugées en 684 s.
- Les notes montent : impression 3,01 → 3,35, langue 3,78 → 4,23, joueurs
  3,82 → 4,02. L'ordre des parties change peu : corrélation de 0,82 à 0,94
  avec les notes d'avant, selon l'axe.
- Le juge tranche davantage : la note la plus probable de l'impression
  passe de 53 % à 65 % de probabilité en moyenne.

## Essai 11 — 3 décembre, 21 h 04 → en cours : 600 s, juge corrigé

**Code.** Celui d'essai10, avec les intitulés des paragraphes du rapport
imposés au juge (05ab373).

**Commande.** Lancé avec les options de la ligne de commande, puis repris
le 4 décembre au matin, après un redémarrage du PC, avec le fichier de
paramètres équivalent, `essais/essai11.toml` (même cadre ; le carnet de
départ y est la copie commitée, `essais/carnet-depart-essai10.md`) :

```
uv run python exps/optimisation/optimiser.py exps/optimisation/essais/essai11.toml
```

**Objectif.** Celui d'essai10 : des parties de 10 minutes, avec un juge
dont les rapports couvrent tous les axes.

**Résultat.** Fini le 4 décembre à 21 h 10, après un redémarrage du PC à
9 h 03 (rien de suspect dans la télémétrie : tout s'arrête net, en charge
normale) et une reprise vers 11 h 25.

- En tête : g02-01 (3,82, 16 parties), g03-04 (3,72), g03-06 (3,71) ; le
  meilleur départ, g00-g04-03, est à 3,61 sur 20 parties. Un progrès
  modeste, de l'ordre du bruit.
- Aucun candidat catastrophique ; le générateur a baissé de lui-même
  `lever_main` (0,01 à 0,03 chez les meilleurs) après les mains levées
  frénétiques de g00-g04-03 (0,5).
- Mais le juge passe à côté de travers essentiels : la partie qu'il note
  4,95 (g02-06, pont-des-corbeaux) vaut environ 3 pour Benjamin et pour
  Claude — une MJ qui dit 71 % des mots et fait les découvertes à la place
  des joueuses, une joueuse presque absente. Sur les 168 parties jugées, la
  MJ dit en moyenne 78 % des mots, sans effet sur la note. D'où
  l'expérience `exps/juge/` : optimiser d'abord le juge.

## Mesure à part — le bruit (30 novembre)

`bruit.py` (a25de9d), résultat dans `resultats/bruit-20261130-195832/` :
g00-exemples, 4 parties × 3 graines × 3 jugements, 150 s, juge Gemma.
L'impression varie de 0,5 à 1,3 point d'une graine à l'autre, et de 0 à
0,2 d'un jugement à l'autre : le bruit vient surtout des parties.
