# Les probabilités et l'état du cache

## But

Lors de `exps/sglang_verifs/`, la même question a donné deux probabilités
différentes : 0,767 sans le cache de préfixe, 0,671 avec. Le participant LLM
tire ses décisions de ces probabilités et réutilise le cache sans cesse
(conception 7) : si elles dépendent de la manière dont le cache a été rempli,
ou de la charge du serveur, le comportement d'un LLM en dépend aussi.

On cherche :

1. si l'écart est reproductible ou aléatoire ;
2. s'il dépend de la manière dont le cache a été rempli (d'un coup, en deux
   fois) ;
3. si la charge du serveur (d'autres générations en cours) change les
   probabilités ;
4. quelle option du serveur en est la cause : le cache en fp8
   (`--kv-cache-dtype fp8_e4m3`) ou des noyaux de calcul qui varient selon le
   lot (`--enable-deterministic-inference` les rend invariants).

## Lancer

Serveur lancé (`doc/serveurs.md`), depuis la racine du dépôt :

```
python exps/cache_probas/mesure.py
```

Le script vide le cache (`/flush_cache`) entre les mesures ; il ne faut donc
pas s'en servir pendant une partie. Pour le point 4, relancer le serveur de
référence en changeant une option à la fois, puis relancer le script ; il
affiche les options du serveur en tête.

## Ce qui est mesuré

Les probabilités des chiffres 1 à 5 après « Choisis un chiffre entre 1 et 5 »,
à température 0 (probabilités brutes), sur un prompt court (31 tokens) et un
long (2 541 tokens, plus qu'un morceau de préremplissage de 2 048), dans ces
situations :

- à froid : cache vidé juste avant ;
- préfixe en cache : la même requête, aussitôt après ;
- cache partiel : seul un préfixe a été calculé avant (4 tokens pour le
  court, tout sauf la question pour le long), puis la même requête répétée ;
- sous charge : huit générations tournent en même temps ;
- seul, après la charge.

Chaque situation est répétée ; le script affiche l'écart maximal des
log-probabilités à la première mesure.

## Résultats

20 et 21 novembre 2026, Gemma 4 26B A4B (NVFP4), commande de référence de
`doc/serveurs.md` puis une option changée (jobs 188 à 195). Probabilité de la
réponse préférée (3), arrondie :

| Situation | court, fp8 | court, bf16 | court, bf16 déterministe | long, fp8 | long, bf16 | long, bf16 déterministe |
|---|---|---|---|---|---|---|
| à froid | 0,903 | 0,903 | 0,815 | 0,947 | 0,977 | 0,983 |
| préfixe en cache, rempli d'un coup | 0,776 | 0,788 | 0,815 | 0,956 | 0,971 | 0,983 |
| cache partiel | 0,254 | 0,653 | 0,815 | 0,988 | 0,986 | 0,983 |
| préfixe en cache, rempli en deux fois | 0,376 | 0,582 | 0,815 | 0,991 | 0,988 | 0,983 |
| pendant 8 générations | 0,376 | 0,338 à 0,376 | 0,815 | 0,991 à 0,994 | 0,988 à 0,993 | 0,983 |

- **À historique du cache égal, le résultat est exactement reproductible.**
  Ce n'est pas du hasard : les probabilités dépendent de la manière dont le
  cache a été rempli (d'un coup, en plusieurs fois, à quel endroit tombent
  les coupures) et, un peu, des requêtes qui tournent en même temps.
- **`--kv-cache-dtype auto` ne change rien avec ce modèle** : l'export NVIDIA
  déclare un cache en fp8, que `auto` reprend (même capacité, 318 314 tokens,
  mêmes probabilités au dix-millième). Il faut `bfloat16`.
- **Le cache en fp8 amplifie les écarts** (sur le court, de 0,90 à 0,25), mais
  n'en est pas la seule cause : en bf16, ils restent nets (de 0,90 à 0,58).
- **`--enable-deterministic-inference` les supprime tous** : mêmes
  probabilités dans toutes les situations, charge comprise.
- Une fois, en fp8, la charge a changé durablement le résultat du prompt long
  (0,991 puis 0,994, resté après la charge) ; pas revu ensuite. Hypothèse non
  vérifiée : une éviction partielle des couches à fenêtre glissante.

**Coût du mode déterministe** (cache en bf16, `exps/sglang_lot/bench.py`,
5 participants, M = 5 ; à comparer aux mesures du 11 novembre dans
`exps/sglang_lot/README.md`) :

| Contexte | Lot `groupe` (médiane) | Génération | Tronc froid |
|---|---|---|---|
| 12 000 | 1 090 ms (149 ms) | 49 tok/s (129) | 7 400 tok/s |
| 30 000 | 1 420 ms (209 ms) | 48 tok/s (125) | 2 900 tok/s ¹ |

Entre parenthèses, la configuration de référence. Le journal du serveur
donne un calcul de prompt à environ 3 500 tokens/s, contre 16 000.

¹ À 30 000 tokens, le cache en bf16 (159 157 tokens, moitié du fp8) ne tient
plus les contextes et les troncs des cinq participants : troncs recalculés,
lots de 45 à 100 s. C'est le coût du bf16, pas du mode déterministe.

Le mode déterministe, tel quel, multiplie par sept la durée d'un lot et
divise par 2,5 la vitesse de génération : hors du budget du temps réel
(spec III.2).
