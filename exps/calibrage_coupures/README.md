# Calibrage de l'exposant de « couper la parole »

**But.** Les parties des essais d'optimisation du 29 novembre (Gemma 4 26B
A4B, départs `conteur` et `defaut`) tournent toutes au ping-pong de
coupures : celle qui vient d'être coupée recoupe aussitôt, souvent avant que
l'autre ait dit un mot. Choisir, pour les configurations de départ, un
exposant de `parole_coupe` (spec III.2) qui rende la coupure rare, d'après
les probabilités que le modèle a réellement données.

**Lancer** (sans serveur, sur des parties enregistrées) :
`uv run python exps/calibrage_coupures/coupures.py PARTIE.json.gz [...]`.

**Ce qui est mesuré.** Pour chaque question `<agir>` où couper était
possible : la probabilité brute de couper (telle que lue sur son numéro,
sans renormalisation), rangée selon l'état présent dit dans la question — le
participant vient d'être coupé, l'autre vient de commencer à parler, l'autre
parle ; puis, pour une série d'exposants k, la probabilité corrigée moyenne
par question et l'intervalle moyen entre deux coupures qu'elle donnerait, à
dix questions par seconde. L'analyse ignore la rétroaction (moins de
coupures, autre transcript) : elle ordonne les exposants, elle ne prédit pas
une partie.

## Résultats

30 novembre 2026, les cinq parties jugées de l'essai4 (15 216 questions où
couper était possible) :

| État | questions | p brute moyenne | médiane | 99 % | k = 1 | k = 0,1 | k = 0,01 |
|---|---|---|---|---|---|---|---|
| vient d'être coupé | 2 165 | 0,049 | 1e-5 | 1 | 2,0 s | 5,3 s | 40 s |
| l'autre commence | 3 210 | 0,033 | 3e-7 | 1 | 3,0 s | 7,5 s | 56 s |
| l'autre parle | 9 841 | 0,0015 | 1e-7 | 0,004 | 65 s | 307 s | 2 700 s |

(intervalle moyen entre deux coupures, par participant qui écoute).

- La distribution est en deux modes : presque toujours négligeable, mais
  dans 1 à 5 % des questions le modèle veut couper à plus de 0,85 — avec
  toute la masse sur les numéros, ce n'est pas un défaut de normalisation.
  Ce sont les moments de chaos : la MJ veut reprendre la main, celle qui
  vient d'être coupée veut finir sa phrase.
- Sur ces probabilités proches de 1, l'exposant mord peu : 0,9 devient 0,21
  par question avec k = 0,1 (la valeur d'`essai-c15`), encore 0,023 avec
  k = 0,01. C'est pourquoi 0,1 ne suffisait pas : la cascade, une fois
  partie, s'entretient.
- **Choix** : k = 0,01 pour toutes les configurations de départ. Hors du
  chaos, une coupure devient rarissime ; il s'agit d'empêcher la première
  cascade. Le cadre de l'optimisation descend à 0,001.

S'interrompre (`interrompre`, 3 804 questions) a la même forme : une
interruption toutes les 3,4 s de parole avec k = 1, 13 s avec k = 0,1,
38 s avec k = 0,03. Les parties de l'essai5, couper à 0,01, l'ont montré :
les auto-interruptions dominaient alors (jusqu'à 13 en 26 s de jeu pour un
participant), et le juge les comptait comme des coupures. **Choix**, le 30
novembre au soir : k = 0,03 pour toutes les configurations de départ.
