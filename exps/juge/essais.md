# Les essais de juges

Chaque lancement de `juger.py` : le code, la commande (le fichier de
paramètres, dans `essais/`), l'objectif et le résultat.

## Juge actuel — 4 décembre, 23 h 40 (11 min)

**Code.** Le juge d'essai11 (rapports par axe, 10 rapports), sans
réflexion.

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/actuel.toml
```

**Objectif.** Le point de départ : ce que le juge actuel fait des exemples
(relève-t-il les travers ? laisse-t-il les témoins ?) et des neuf parties.

**Résultat.** 6 exemples sur 20 dans les bornes. Le juge voit les travers
flagrants : la MJ qui découvre à la place des joueuses (mj_laisse 1,07),
qui dicte les ressentis (1,05), qui relance sans attendre (impression 2,05),
qui s'interrompt (fluidité 2,63). Il ne voit pas les autres et note
presque 5 la MJ qui monopolise la parole (4,92), les questions fermées
(4,62), la mise en place incomplète (4,84), les personnages non présentés
(4,77), les répétitions (4,99), les didascalies (4,98). Zorro muet :
relevé, mais excusé par son tempérament (« cohérent avec son profil »),
mj_repartit 4,43. Les joueuses qui font comme si elles savaient : 4,47,
plus que leur témoin (4,22). Parties : la partie à 4,95 reste à 4,63 ; les
contrôles restent bas (1,02 à 2,42).

## Juge avec réflexion — 4 décembre, 23 h 52 (31 min)

**Code.** Le même juge, qui réfléchit avant chaque rapport (6 000 tokens au
plus, niveau `xhigh`, le défaut de Qwen3.8, tirage conseillé par Qwen pour
la réflexion) ; 5 rapports au lieu de 10, pour un coût comparable.

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/reflexion.toml
```

**Objectif.** La réflexion aide-t-elle le juge à voir ce qui ne se voit pas
au fil du texte (Benjamin, 4 décembre) ? À comparer au juge actuel, avec le
temps et le bruit.

**Résultat.** 5 exemples sur 20 dans les bornes ; près de trois fois plus
lent, avec moitié moins de rapports. La réflexion ne fait pas voir les
travers : elle resserre l'échelle autour de 3 et 4. Les travers non vus
baissent d'environ un point (MJ qui monopolise 4,00 d'impression,
personnages non présentés 3,02) mais les témoins aussi (3,40 à 4,29 au
lieu de 4,67 à 4,92), et les contrôles remontent (la MJ qui parle seule
1,98, le chaos des mains 2,77) : le juge discrimine moins. Les notes
deviennent presque entières (3,00, 3,99, 4,00) : après une réflexion, une
seule note emporte presque toute la probabilité. Un aveuglement révélateur
(exemple 05) : la réflexion conclut « deux joueurs seulement », sans voir
Zorro, présent à la table mais absent du transcript — ce qui ne se dit pas
ne se voit pas.

## Juge avec réflexion, rapports à la température 1 — 5 décembre, 0 h 24 (31 min)

**Code.** Le juge avec réflexion, dont les rapports sont tirés comme la
réflexion (température 1, top-k 20, top-p 0,95) au lieu de 0,3.

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/reflexion-t1.toml
```

**Objectif.** Pour voir (Benjamin, 4 décembre) : un rapport plus libre
relève-t-il davantage, et à quel prix en bruit ?

**Résultat.** 7 exemples sur 20 dans les bornes : à peu près comme à 0,3
(même resserrement, mêmes travers non vus) ; un seul passage par élément ne
permet pas de distinguer les deux tirages.

## Ce que disent ces trois essais (5 décembre)

Les travers non vus le sont par tous les juges : c'est ce que le juge
cherche qu'il faut changer, pas sa façon de réfléchir. Les critères ne
nomment pas ces travers (présenter la situation et les personnages, ne pas
monopoliser, ne pas poser de questions fermées, demander quand on ne sait
pas), et ce qui ne se dit pas — un joueur muet — ne se voit pas dans un
transcript. Les bornes de mj_repartit pour les exemples à deux joueuses
(06) sont mal choisies : le juge le juge non évaluable ; l'impression, elle,
relève le travers.

## Juge v2 — à lancer

**Code.** `variantes/v2.toml` : les travers que les trois premiers juges ne
voyaient pas nommés dans les critères (mise en place et personnages
présentés, pas de redites, découvertes laissées aux joueurs, questions
ouvertes, pas de monologues, chaque joueur présent sollicité, temps laissé
pour répondre, joueurs qui demandent ce qu'ils ne savent pas, oral sans
didascalies) ; une liste de points à vérifier ; des mesures calculées sur
le transcript dans le message (`jidar.optimisation.mesures` : part des
mots de chacun, silences, coupures ; sans les relances de la MJ restées
sans réponse, une mesure trop fragile, Benjamin). Sans
réflexion, 10 rapports. Les bornes des exemples 06 portent désormais sur
l'impression (mj_repartit y était jugé non évaluable).

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/v2.toml
```

**Objectif.** Que le juge voie les travers de la collection, sans devenir
sévère avec les témoins, et revoie la partie à 4,95 vers 3.

**Résultat.** À venir.
