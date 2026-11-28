# Coût de l'enregistrement pour le serveur

**But.** Une partie réelle à 5 LLM enregistrée (`demo_llm.py --mj-llm
--enregistrement`, Qwen3.8-27B INT4, 28 novembre) a avancé de 10 s de jeu en
1182 s, à 2,5 s par évaluation de lot. L'enregistrement demande au serveur les
20 tokens les plus probables à chaque évaluation (`top_logprobs_num`) et
détokenise sans cesse des bouts de prompts (conception 8.3) : y est-il pour
quelque chose, ou la lenteur vient-elle de la partie (188 événements en 10 s,
des coupures en boucle) et du modèle ?

**Lancer** (serveur lancé, par le relais) :
`python exps/cout_enregistrement/mesure.py [--tokens 6000,30000]`.

**Mesures**, par taille de tronc :

1. latence d'une évaluation (5 participants en même temps, 3 fins chacun, une
   fin de tronc nouvelle à chaque tour), sans et avec `top_logprobs_num=20`,
   en alternance ;
2. latence des détokenisations (un token, cent, le prompt entier) ;
3. latence des évaluations pendant qu'un fil détokenise sans arrêt, comme
   celui de l'enregistrement.

Les résultats bruts ne sont pas commités (sortie du relais dans `exps/jobs/`).

## Résultats

28 novembre, Qwen3.8-27B INT4 (W4A16, cache fp8), SGLang 0.5.23, relais
(travail 375). Troncs de 6000 tokens (la taille du début d'une partie) :

| Mesure | sans `top_logprobs_num` | avec (20) |
|---|---|---|
| évaluation, médiane / max | 1646 / 7989 ms | 1353 / 7263 ms |
| évaluation pendant un fil qui détokenise sans arrêt | 2648 / 3639 ms | 2781 / 3643 ms |

Détokeniser : 2,0 ms pour un token ou cent, 4,4 ms pour 6000 (médianes). Le
fil de la mesure 3 traite 127 sorties par seconde, quarante fois plus que
l'enregistrement de la partie lente (3939 décisions en 1182 s, 3,3 par
seconde) : il ralentit alors les évaluations de 70 %, ce qui laisse à
l'enregistrement réel une part de l'ordre du pour cent.

**Conclusion.** L'enregistrement n'explique pas la lenteur : les tokens les
plus probables ne coûtent rien de mesurable, les détokenisations presque
rien à son rythme. Elle vient de la partie et du modèle : une évaluation
de lot à cinq participants prend déjà 1,4 à 1,6 s sur des troncs de 6000
tokens (2,5 s en moyenne dans la partie, avec les générations en même
temps) ; et la partie a demandé 1292 évaluations pour 280 frontières (258
par participant là où des lots de 5 ticks en demanderaient 56), parce que
les coupures en boucle (188 événements en 10 s) raccourcissent les lots et
font reposer les questions.

Les troncs de 30 000 tokens, cinq participants à la fois, dépassent ce que
le cache tient pendant leur mise en cache (trois fins chacun) : la mesure
s'y enlise, sans rien apprendre de plus.
