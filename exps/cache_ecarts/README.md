# Les écarts de probabilités selon l'état du cache

## But

Avec Gemma 4 26B A4B (NVFP4) sur SGLang, les probabilités rendues pour un même
prompt dépendent de la manière dont son préfixe a été calculé : d'un coup, en
plusieurs fois, ou en partie repris du cache (`exps/cache_probas/`,
`doc/service-llm.md` § 9). Sur une question presque à égalité, 0,90 à froid
devient 0,25 avec une partie du préfixe en cache ; dans les tests de discipline,
Walter lève la main avec 0,11 puis 0,99.

Questions (Benjamin, 23 novembre 2026) :

1. Est-ce un comportement normal, ou un bug ?
2. Si c'est un bug : de SGLang, de Gemma 4, ou de la combinaison des deux ?

Les scripts de ce dossier ne dépendent pas du code de jidar ni d'aucune
bibliothèque extérieure (bibliothèque standard de Python seulement) : ils
parlent directement à l'API native de SGLang, ou à celle de vLLM
(`serveur.py` reconnaît le serveur qui répond).

Textes mesurés (`textes/`) :

- trois prompts réels des tests de discipline, copiés ici
  (`exps/qualite_jeu/prompts/` n'est pas commité) : `d1-walter`, `d4-vera`,
  `d6-vera-parole` ; leur fin est une vraie décision de jidar ;
- pour chaque modèle étudié, les mêmes conversations, suivies de sa réponse,
  d'une demande de récit et d'un récit d'environ 700 tokens qu'il a écrit
  lui-même (`textes/<modèle>/*-recit.txt`, produits une fois par
  `generer_textes.py`, puis commités). Les positions mesurées tombent dans ce
  récit, donc dans un tour du modèle. Les récits de Gemma 4 26B A4B ont été
  produits avec la configuration de référence, en complétant les prompts
  bruts ; ceux des autres modèles passent par le gabarit de chat du serveur
  (consignes et message repris des prompts).

Pourquoi les récits : un modèle instruit n'est entraîné qu'à prédire ses
propres tours. Dans le tour utilisateur d'un prompt, ses prédictions sont hors
de son domaine (token effectif en tête 33 à 42 % du temps, log-probabilité
moyenne de -5 à -8, prédictions incongrues), et tout y bouge davantage. Dans
ses récits : 88 à 97 % et -0,2 à -0,3.

## Ce qu'on sait déjà (23 novembre 2026)

- **Un écart existe partout, et c'est admis.** Quand le préfixe vient du
  cache, le serveur calcule la suite par un autre chemin que le préremplissage
  complet (autre découpage du calcul de l'attention, autres tailles de
  matrices) : les additions en virgule flottante ne se font pas dans le même
  ordre, et les résultats diffèrent aux derniers bits. Le même ticket existe
  chez SGLang pour Gemma 4 (sgl-project/sglang#34683) et chez vLLM
  (vllm-project/vllm#40896) ; le mode déterministe des deux serveurs vise
  justement à l'éviter.
- **Mais l'ampleur attendue est petite.** Dans le ticket SGLang (Gemma 4 12B
  en bf16, sur B200), le cache décale les log-probabilités d'environ 0,001 au
  premier token, et d'au plus 0,1 sur toute une génération : assez pour faire
  basculer une égalité parfaite, pas plus. Chez nous, au premier token d'un
  prompt de 31 tokens, l'écart atteint 1,3 en log-probabilité (0,90 contre
  0,25) : mille fois plus.
- **Un amplificateur plausible : le modèle quantifié.** Le checkpoint de NVIDIA
  quantifie en NVFP4 les poids *et les activations* des experts (recette
  `nvfp4_experts_only`) ; quantifier une activation sur 4 bits, ou choisir 8
  experts sur 128, sont des opérations discontinues : un écart minuscule en
  amont peut faire basculer un arrondi ou un expert, et l'écart grossit couche
  après couche. Indice dans un autre moteur (kekzl/imp#2168) : avec ce même
  checkpoint, le premier token valait 0,64 ou 0,78 selon le processus du
  serveur ; le correctif fixe l'algorithme de multiplication de matrices, ce
  qui laisse penser que ce seul choix suffisait à produire l'écart.
- NVIDIA ne documente ce checkpoint qu'avec vLLM (fiche du modèle sur Hugging
  Face) ; SGLang le sert, sans validation annoncée.

## Sources (recherche du 23 novembre 2026, au soir)

Ce que la littérature dit du phénomène, à mettre en regard de nos mesures :

- **Pourquoi un serveur n'est pas reproductible** : Thinking Machines,
  « Defeating Nondeterminism in LLM Inference » (septembre 2025,
  https://thinkingmachines.ai/blog/defeating-nondeterminism-in-llm-inference/) :
  la cause principale n'est pas le parallélisme mais l'absence d'invariance
  au lot (le calcul dépend de la taille du lot, donc de la charge). SGLang en
  a tiré son mode déterministe, compatible avec le cache de préfixe
  (https://www.lmsys.org/blog/2025-09-22-sglang-deterministic).
- **La précision compte** : Yuan et al., « Understanding and Mitigating
  Numerical Sources of Nondeterminism in LLM Inference » (NeurIPS 2025,
  arXiv 2506.09501) : moins de bits de mantisse, plus de variabilité ; calculer
  en FP32 la réduit.
- **Le cache de préfixe change les résultats, et la quantification amplifie
  cet effet** : « Same Request, Different Answer: Quantization Amplifies
  Cache-Induced Divergence in LLM Serving » (arXiv 2609.04748, prépublication) :
  sur llama.cpp, la part des épisodes qui divergent entre cache et sans cache
  passe de 37 % en F16 à 82 % en 4 bits ; le chemin de calcul quantifié, plus
  que les poids arrondis, en serait la cause. Formats GGUF, pas NVFP4.
- **Le même effet dans SGLang avec Gemma 4** : sgl-project/sglang#34683
  (Gemma 4 12B en bf16 : écarts d'environ 0,001 à 0,1, que le mode
  déterministe supprime).
- **NVFP4 et bruit des serveurs** : « The Noise Floor of a Quantization
  Comparison » (arXiv 2611.15671, prépublication) : sur vLLM, un simple
  redémarrage change 0 décision en bf16 mais 20 à 22 en NVFP4 ; un
  changement de moteur ou de taille de lot en change de 6 à 16 ;
  kekzl/imp#2168 : Gemma 4 26B A4B NVFP4, deux distributions selon le
  processus (choix d'algorithme de multiplication de matrices).
- **Les modèles quantifiés « basculent »** : Dutta et al., « Accuracy is Not
  All You Need » (NeurIPS 2024, arXiv 2407.09141) : à exactitude égale, beaucoup
  de réponses changent ; seul le W8A16 (activations en 16 bits) y échappe.
- **Fragilité du NVFP4 sur SM120** : flashinfer-ai/flashinfer#2723 (noyaux
  d'experts en NVFP4 qui produisaient des sorties fausses sur SM120 ; pas notre
  cas, nos sorties sont justes) ; la fiche d'un Qwen3.8-27B NVFP4 W4A4
  (friendli.ai) conseille de couper le cache de préfixe pour des évaluations
  reproductibles, le mode invariant au lot de vLLM refusant ce modèle.

## Hypothèses

- **H1 — bruit normal, amplifié par le modèle.** Le calcul est juste ; ses
  écarts d'arrondi, inévitables, sont grossis par la quantification des
  activations ou le routage des experts. Ce serait le comportement « normal »
  de ce modèle quantifié, sur n'importe quel serveur.
- **H2 — calcul faux dans SGLang** sur le chemin « préfixe en cache, puis la
  suite », pour ce qui est propre à Gemma 4 : fenêtre glissante (1 024 tokens
  sur ce modèle), clés et valeurs communes des couches globales, p-RoPE.
- **H3 — le cache en fp8**, sans facteurs d'échelle dans l'export : à froid,
  l'attention entre les tokens d'un même morceau se fait sur des valeurs en
  bf16, tandis qu'un préfixe repris du cache est relu en fp8. Écart
  systématique plutôt que bug ; on sait déjà qu'il amplifie (de 0,90 à 0,25 en
  fp8, à 0,58 en bf16), pas qu'il explique tout.

## Ce qui tranchera

- **Le signe de l'écart.** Sur le texte réel, un bruit de calcul déplace les
  log-probabilités des tokens effectifs autant vers le haut que vers le bas :
  moyenne nulle aux erreurs près. Un calcul faux prédit moins bien le texte :
  moyenne nettement négative.
- **Où tombent les écarts.** Concentrés dans les 1 024 tokens qui suivent la
  coupure du cache : la fenêtre glissante est en cause.
- **Une vérification interne.** À froid, un texte de plus de 2 048 tokens est
  déjà prérempli en deux morceaux (`--chunked-prefill-size 2048`) : le second
  reprend le premier depuis le cache, exactement comme la variante
  `coupure-2048`. Les deux doivent coïncider au bit près ; sinon, le chemin du
  cache diffère de celui des morceaux.
- **L'échelle de comparaison.** Les mêmes écarts, provoqués par des
  changements sans rapport avec le cache (requêtes concurrentes, autres
  noyaux d'attention, mode déterministe, autre taille de morceau) : si le
  cache n'écarte pas plus qu'eux, c'est H1.
- **La localisation (question 2)**, par élimination :
  - même symptôme avec vLLM sur le même checkpoint → le modèle quantifié ;
    absent avec vLLM → SGLang ;
  - sur SGLang, Gemma 4 en bf16 (ni FP4 ni experts) propre et Qwen3.6-35B-A3B
    en NVFP4 (experts en FP4, pas de fenêtre glissante) atteint → la
    quantification des experts ; l'inverse → Gemma 4 sur SGLang.

## Étapes

Chaque étape demande à Benjamin de lancer un serveur (`doc/serveurs.md`) et le
relais ; les mesures passent par le relais.

| Étape | Serveur | Ce qu'elle dit |
|---|---|---|
| A | référence, tel quel (faite le 23 novembre) | ampleur, signe, localisation, vérification interne |
| B1 | référence, `--kv-cache-dtype bfloat16` (faite le 23 novembre) | part du cache en fp8 (H3) |
| B2 | référence, `--chunked-prefill-size 8192` | à froid sans morceaux : effet du découpage seul (`compare.py`) |
| B3 | référence, `--attention-backend triton` | autres noyaux d'attention : écart « innocent », et le cache avec ces noyaux |
| B4 | référence, `--enable-deterministic-inference` | le calcul invariant : contrôle |
| B5 | référence, `--disable-radix-cache` | sans cache de préfixe, toutes les variantes doivent coïncider |
| C1 | Qwen3.6-35B-A3B NVFP4 (faite le 23 novembre) | experts en FP4, sans fenêtre glissante |
| C2 | Gemma 4 12B en bf16 (faite le 23 novembre) | architecture Gemma 4 sans quantification ni experts |
| B6 | référence, autre `--moe-runner-backend` | impossible : SGLang n'accepte que `flashinfer_cutlass` pour des experts en NVFP4 (voir le journal) |
| D | vLLM, même checkpoint NVFP4 (faite le 23 novembre) | le noyau de SGLang, ou la quantification ? |
| C3 | Gemma 4 26B A4B, poids seuls en 4 bits (`Intel/gemma-4-26B-A4B-it-int4-AutoRound`) | les activations en FP4, ou le routage des experts ? |
| C4 | Qwen3.8-27B NVFP4 : dense, MLP et `lm_head` en NVFP4, attention en FP8 (faite le 23 novembre) | un modèle sans experts mais quantifié en FP4 : bruité (la quantification) ou calme (le routage) ? |
| E2 | Gemma 4 12B en bf16 sur vLLM (faite le 23 novembre) | le bruit propre de vLLM, pour lire E |
| G | Gemma 4 12B QAT W4A16 (Google) sur vLLM (faite le 24 novembre) | le même, en taille qui tient la capacité |
| H | Gemma 4 12B en bf16 sur SGLang, cache en fp8 (faite le 24 novembre) | le 12B tient-il la capacité sur SGLang, et que coûte le cache en fp8 ? |
| I | Gemma 4 12B quantifié en FP8 au chargement (`--quantization fp8`) sur SGLang, cache en bf16 (faite le 24 novembre) | des activations en 8 bits sont-elles calmes ? |
| J | Muse Glimmer 30B INT4 W4A16 (`RedHatAI/Muse-Glimmer-30B-INT4`) sur SGLang, cache en bf16 (faite le 24 novembre) | un autre modèle dense aux poids seuls quantifiés, que SGLang charge |
| K | Ministral 3 14B Instruct (`mistralai/Ministral-3-14B-Instruct-2512`) sur SGLang, poids chargés en bf16, cache en bf16 (faite le 25 novembre) | un dense de la famille Mistral, références pour le français |
| L | Nemotron 3.5 Lightning 30B-A3B NVFP4 (`nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4`) sur SGLang, experts en W4A16, cache en bf16, état récurrent en fp32 (faite les 25 et 27 novembre) | un hybride Mamba-2 au contexte très léger |
| M | gpt-oss-20b (`openai/gpt-oss-20b`) sur SGLang, experts MXFP4 calculés en bf16 (Marlin), cache en bf16 (faite le 27 novembre) | un modèle à experts au contexte très léger |
| N | cache en NVFP4 (4 bits) : Ministral 3 14B sur SGLang, avec un correctif (faite le 27 novembre) | ce qu'un cache en 4 bits, qui multiplie la capacité, ajoute au bruit |
| O | Mistral Small 3.1 24B W4A16 (Red Hat) sur SGLang, cache en NVFP4, avec le correctif de l'étape N (faite le 27 novembre) | un dense de 24B à attention ordinaire, poids seuls quantifiés |
| P | Qwen3.8-27B W4A16 (`RedHatAI/Qwen3.8-27B-INT4`) sur SGLang : cache en NVFP4, puis en fp8 (faite le 27 novembre) | le même modèle qu'à l'étape C4, poids seuls quantifiés |
| F | Gemma 4 31B QAT W4A16 (Google) sur vLLM (faite le 23 novembre) | un modèle dense aux poids seuls quantifiés est-il calme ? (candidat, `doc/service-llm.md` § 7) |
| E | Gemma 4 26B A4B en W4A16 (poids en 4 bits, activations en 16 bits) sur vLLM : `cyankiwi/gemma-4-26B-A4B-it-AWQ-4bit`, sinon `GotoAI-Inc/gemma-4-26B-A4B-it-W4A16` | piste pour jidar (décision de Benjamin, 23 novembre) : moins de bruit qu'en NVFP4, dans le même budget de mémoire ? |
| E | transformers, petit Gemma 4 | la distribution de référence, et le bruit d'une implémentation de référence |

Après A, B1, C1, C2 et D : C3 n'a pas pu se charger (journal), ni Gemma 4
31B en NVFP4 (trop gros) ; C4 a posé la même question avec un modèle déjà
téléchargé. Le diagnostic est clos ; B4 (mode déterministe) n'est utile que si
ce mode est envisagé pour jidar. L'étape E essaie une piste de solution : la
quantification des poids seuls (W4A16). Mesurée sur les récits de Gemma 4 26B
(même modèle de base, même tokeniseur), elle se compare directement à A (SGLang,
NVFP4) et à D (vLLM, NVFP4). Ne pas activer `VLLM_MARLIN_USE_ATOMIC_ADD`
(additions atomiques : sommes dans un ordre variable). B4 (très lent) se fera à la
fin, réduit ; B2, B3 et B5 seulement si les étapes C ou D le demandent (le
backend d'attention est déjà `triton`, choisi par SGLang).

## Lancer

Serveur lancé, depuis la racine du dépôt (ou par le relais :
`{"script": "cache_ecarts/mesure.py", "args": ["--etiquette", "ref"]}`) :

```
python exps/cache_ecarts/generer_textes.py                 # récits du modèle servi, une fois
python exps/cache_ecarts/mesure.py --etiquette ref --recits # ses récits
python exps/cache_ecarts/mesure.py --etiquette ref          # les trois prompts
python exps/cache_ecarts/compare.py resultats/A.json resultats/B.json [--a froid] [--b froid]
python exps/cache_ecarts/lecture.py resultats/A.json --texte d1-walter-recit
```

Pour vLLM (étape D), le serveur doit être lancé avec `VLLM_SERVER_DEV_MODE=1`
(pour vider le cache) et `--enable-prompt-tokens-details` (pour connaître les
tokens repris du cache) ; commande dans « Étape D ». vLLM ne donne la
log-probabilité du token effectif que s'il est parmi les 20 meilleurs : les
autres positions sont ignorées (le dénominateur des bascules compte les
positions comparables).

`lecture.py` affiche, position par position, le token effectif, sa
probabilité et ce que le modèle attendait (le serveur décode les tokens).

`mesure.py` vide le cache entre les variantes : pas pendant une partie ni une
autre expérience. Environ cinq minutes pour trois textes. Il affiche les réglages du
serveur, un tableau par texte, un tableau des textes réunis, et enregistre
tout dans `resultats/` (non commité) pour `compare.py`.

## Ce qui est mesuré

Pour chaque texte, 40 positions réparties dans ses 400 derniers tokens, puis
le texte entier. À chaque position, une requête : le texte coupé là, et la
distribution du token suivant (les 20 meilleurs, et la log-probabilité du
token effectif du texte). C'est ce que lit le participant LLM pour décider.
Seules changent les requêtes qui précèdent chaque mesure, donc l'état du
cache :

- `froid`, `froid-bis` : cache vidé (la seconde vérifie la reproductibilité) ;
- `chaud` : le préfixe entier calculé juste avant ;
- `coupure-k` : cache vidé, puis les k premiers tokens calculés seuls ;
- `avant-200`, `avant-40` : cache vidé, puis le texte calculé jusqu'à 200 ou
  40 tokens avant la position (le cas d'un participant dont le contexte vient
  de grandir) ;
- `morceaux-40` : le texte calculé par morceaux de 40 tokens, sans jamais
  vider le cache, les mesures intercalées dans l'ordre (comme une partie) ;
- `charge-chaud` : comme `chaud`, pendant quatre générations concurrentes
  (SGLang refuse de vider le cache pendant qu'elles tournent) ; la ligne
  `charge-chaud/chaud` compare deux mesures au même état du cache, qui ne
  diffèrent que par les requêtes voisines ;
- `entrees` : les mêmes distributions lues dans les log-probabilités d'entrée
  d'une seule requête à froid sur le texte entier (`logprob_start_len`).

La colonne `cache` vérifie les tokens repris du cache (la valeur, `conforme`
si elle suit la position, ou le nombre d'écarts à l'attendu).

Colonnes, par rapport à `froid` : `Δ moyen` (moyenne signée des écarts de
log-probabilité du token effectif, et son erreur type), `|Δ| moy`, `p95`, `max`
(leur ampleur), `VT moy`, `VT max` (variation totale entre les distributions
des 20 meilleurs tokens, par position), `bascules` (positions où le token le
plus probable change), `VT fin` (variation totale sur la distribution après le
texte entier : la décision, pour un prompt). Sous le tableau : l'écart moyen
selon la distance à la coupure (0-64, 64-512, 512-1024, au-delà), et la
décision à froid face à la variante qui s'en écarte le plus.

## Journal des lancements

Tous les lancements, échecs compris, dans l'ordre. Les résultats bruts sont
dans `resultats/` (non commités) ; les sorties complètes dans
`exps/jobs/<job>.log` (non commités non plus).

| Date | Job | Serveur | Textes | Résultats | Remarque |
|---|---|---|---|---|---|
| 23/11 16:49 | 202 | référence | prompts | — | échec : SGLang rend `None` pour la première position ; corrigé |
| 23/11 16:55 | 203 | référence | prompts | perdu | première méthode (log-probabilités d'entrée, tour utilisateur) : abandonnée ; fichier effacé par erreur |
| 23/11 16:59 | 204 | référence | — | — | `lecture.py` sur 203 : prédictions incongrues dans le tour utilisateur |
| 23/11 17:05 | 205 | référence | prompts | — | échec : SGLang refuse de vider le cache sous charge ; corrigé |
| 23/11 17:05 | 206 | référence | prompts | `20261123-171018-…-ref.json` | méthode actuelle ; tour utilisateur |
| 23/11 17:12 | 207 | référence | — | `textes/*-recit.txt` | `generer_textes.py` : les trois récits |
| 23/11 17:13 | 208 | référence | récits | `20261123-171847-…-ref-recits.json` | étape A |
| 23/11 17:27 | 209 | B1 : cache en bf16 | récits | `20261123-173229-…-b1-kv-bf16.json` | étape B1 |
| 23/11 17:42 | 210 | C1 : Qwen3.6-35B-A3B NVFP4 | — | `textes/Qwen3.6-35B-A3B-NVFP4/` | récits ; celui de d6 ne fait que 113 tokens |
| 23/11 17:42 | 211 | C1 : Qwen3.6-35B-A3B NVFP4 | récits | `20261123-174627-…-c1.json` | étape C1 ; d6 écarté |
| 23/11 17:57 | 212 | C2 : Gemma 4 12B bf16 | — | `textes/gemma-4-12B-it/` | récits ; celui de d6 ne fait que 254 tokens |
| 23/11 17:58 | 213 | C2 : Gemma 4 12B bf16 | récits | `20261123-180930-…-c2.json` | étape C2 ; d6 écarté |
| 23/11 18:20 | — | B6 | — | — | `--moe-runner-backend cutlass` : « not supported for NVFP4 MoE » ; sans l'option (choix automatique) : `AttributeError: 'FusedMoE' object has no attribute 'g1_scale_c'`. B6 abandonnée |
| 23/11 18:39 | 214 | D : vLLM 0.34.0 | — | — | échec : vLLM, en mode développeur, répond aussi à `/server_info` et a été pris pour SGLang ; détection corrigée |
| 23/11 18:40 | 215 | D : vLLM 0.34.0 | récits de Gemma 4 26B | `20261123-184445-…-d-vllm.json` | étape D |
| 23/11 18:54 | — | C3 : vLLM 0.34.0, `Intel/gemma-4-26B-A4B-it-int4-AutoRound` | — | — | échec au chargement des experts : `The size of tensor a (11) must match the size of tensor b (12) at non-singleton dimension 1` (`_load_w2`) ; la fiche ne documente que transformers |
| 23/11 19:05 | — | C3 bis : SGLang, `nvidia/Gemma-4-31B-IT-NVFP4` (dense, NVFP4) | — | — | échec : les poids prennent 30 Go, plus de place pour le cache |
| 23/11 19:12 | 216 | C4 : Qwen3.8-27B NVFP4 | — | `textes/Qwen3.8-27B-NVFP4/` | récits ; celui de d4 ne fait que 118 tokens |
| 23/11 19:12 | 217 | C4 : Qwen3.8-27B NVFP4 | récits | `20261123-192012-…-c4.json` | étape C4 ; d4 écarté |
| 23/11 20:08 | 218 | E : vLLM 0.34.0, `cyankiwi/gemma-4-26B-A4B-it-AWQ-4bit` (W4A16) | récits de Gemma 4 26B | `20261123-201349-…-e-w4a16-vllm.json` | étape E |
| 23/11 20:17 | — | E sur SGLang 0.5.23, `cyankiwi/gemma-4-26B-A4B-it-AWQ-4bit` | — | — | échec au chargement : `gptq_marlin_repack` : « size_n = 8608 is not divisible by tile_n_size = 64 » (2 × 4 304, la largeur de la tour de vision, que ce checkpoint quantifie) ; essayer `GotoAI-Inc/gemma-4-26B-A4B-it-W4A16`, qui la laisse en bf16 |
| 23/11 20:27 | — | E sur SGLang 0.5.23, `GotoAI-Inc/gemma-4-26B-A4B-it-W4A16` | — | — | échec à la capture des graphes CUDA : le noyau des experts W4A16 de SGLang (`compressed_tensors_wNa16_moe`) n'accepte que l'activation SiLU (« Only SiLU activation is supported »), Gemma 4 utilise une GELU. SGLang ne sert pas Gemma 4 26B A4B en W4A16 |
| 23/11 20:32 | 219 | E2 : vLLM 0.34.0, Gemma 4 12B bf16 | récits du 12B | `20261123-204305-…-e2-vllm-bf16.json` | étape E2 ; d6 écarté |
| 23/11 23:13 | 220 | F : vLLM 0.34.0, `google/gemma-4-31B-it-qat-w4a16-ct` | — | `textes/gemma-4-31B-it-qat-w4a16-ct/` | récits ; d1 : 428 tokens (juste assez), d6 : 198 |
| 23/11 23:13 | 221 | F : vLLM 0.34.0, Gemma 4 31B QAT W4A16 | récits du 31B | `20261123-233650-…-f-31b-qat-vllm.json` | étape F ; d6 écarté ; 23 minutes |
| 23/11 23:57 | 222 | G : vLLM 0.34.0, `google/gemma-4-12B-it-qat-w4a16-ct` | récits du 12B en bf16 (d1, d4) | `20261124-000336-…-g-12b-qat-vllm.json` | étape G ; 6 minutes |
| 24/11 00:12 | — | G sur SGLang 0.5.23, `google/gemma-4-12B-it-qat-w4a16-ct` | — | — | échec au chargement : `Attempted to load weight (torch.Size([3840, 640])) into parameter (torch.Size([3840, 1536]))` ; SGLang ne sert pas ce checkpoint |
| 24/11 00:20 | 223, 224 | H : SGLang 0.5.23, Gemma 4 12B bf16, cache fp8, `--swa-full-tokens-ratio 0.15` | — | — | `serveur_info.py` : 86 172 tokens globaux, 12 925 de fenêtre, 2,63 Go de cache ; `serveur_info.py` affiche désormais ces réserves |
| 24/11 00:22 | 225 | H : idem | récits du 12B (d1, d4) | `20261124-002935-…-h-12b-bf16-sglang-fp8.json` | étape H ; 7 minutes |
| 24/11 00:36 | 226 | H, `--swa-full-tokens-ratio 0.06` | — | — | `serveur_info.py` : 156 113 tokens globaux, 9 366 de fenêtre |
| 24/11 00:37 | 227 | H, idem | — | `exps/jobs/227-h-bench.log` (le banc n’écrit ses résultats qu’à la fin) | `sglang_lot/bench.py`, 5 participants : lots de 10 s, troncs recalculés (`exps/sglang_lot/README.md`) ; serveur arrêté pendant la mesure à 30 000 tokens |
| 24/11 01:00 | 228 à 231 | G : vLLM 0.34.0, 12B QAT, `--max-model-len 32768 --max-logprobs 100` | — | `exps/sglang_lot/results/20261124-010251.json` à `…-010657.json` | `sglang_lot/bench.py` : 5 participants (`--top 20` puis `100`), puis 2 et 4 à 30 000 tokens ; aucun recalcul, mais lots de 760 ms à 4 × 30 000 (`exps/sglang_lot/README.md`) |
| 24/11 01:19 | 232 à 234 | G, avec `--max-num-batched-tokens 8192 --generation-config vllm` | — | `exps/sglang_lot/results/20261124-012024.json` à `…-012300.json` | `sglang_lot/bench.py`, 2, 4 et 5 participants : rien ne change |
| 24/11 01:29 | 235 | I : SGLang 0.5.23, Gemma 4 12B, `--quantization fp8`, cache en bf16 | — | — | `serveur_info.py` : poids 13,7 Go, cache 12,7 Go ; 207 765 tokens globaux, 31 164 de fenêtre |
| 24/11 01:30 | 236 | I : idem | récits du 12B (d1, d4) | `20261124-013447-…-i-12b-fp8-sglang.json` | étape I |
| 24/11 01:35 | 237 à 239 | I : idem | — | `exps/sglang_lot/results/20261124-014302.json` à `…-014608.json` | `sglang_lot/bench.py`, 5, 2 et 4 participants (`exps/sglang_lot/README.md`) |
| 24/11 01:50 | — | SGLang 0.5.23, Gemma 4 12B, `--torchao-config int8wo` (poids seuls en 8 bits) | — | — | échec : option inconnue de cette version (elle figure encore dans l'ancienne documentation) |
| 24/11 01:57 | — | SGLang 0.5.23, Gemma 4 12B, `--load-format bitsandbytes` (poids seuls en NF4) | — | — | échec : bitsandbytes absent de l'image ; installé au lancement (`pip install "bitsandbytes>=0.45"`), le chargeur de Gemma 4 ne trouve pas `model.language_model.layers.0.mlp.down_proj.qweight` |
| 24/11 02:40 | 240 | J : SGLang 0.5.23, `RedHatAI/Muse-Glimmer-30B-INT4`, cache en bf16 | — | — | `serveur_info.py` : poids 21,4 Go, cache 4,9 Go ; 274 516 tokens globaux, 41 177 de fenêtre ; attention `flashinfer` |
| 24/11 02:42 | 241 | J : idem | — | `textes/Muse-Glimmer-30B-INT4/` | récits ; le modèle raisonne d'abord (canal `to=self`) : celui de d1 est un récit, ceux de d4 et d6 des raisonnements en anglais |
| 24/11 02:44 | 242 | J : idem | récits du modèle (d1, d4, d6) | `20261124-030203-…-j-glimmer-int4-sglang.json` | étape J ; 19 minutes |
| 25/11 03:20 | 309 | K : SGLang 0.5.23, `mistralai/Ministral-3-14B-Instruct-2512` (sans `--language-model-only`, refusé) | — | — | `serveur_info.py` : poids 26,6 Go (chargés sans quantification), cache 11,2 Go, 73 723 tokens |
| 25/11 04:00 | 320 | K : idem | — | `textes/Ministral-3-14B-Instruct-2512/` | récits |
| 25/11 04:02 | 322 | K : idem | récits du modèle (d1, d4, d6) | `20261125-040231-…-k-ministral-14b-bf16-sglang.json` | étape K ; 9 minutes. Le travail 321 avait échoué : `/flush_cache` répond 500 quand le module d'images est chargé (bogue de SGLang) ; `serveur.py` l'accepte désormais si une sonde mise en cache n'y est plus, et pose les tokens spéciaux que le serveur ne reconnaît pas écrits en texte |
| 25/11 04:44 | 323 | L : SGLang 0.5.23, Nemotron NVFP4, `extra_buffer_lazy`, sans graphes CUDA | — | — | `serveur_info.py` : poids 20,3 Go, 263 164 tokens de cache (1,5 Go) |
| 25/11 04:50 | 327 | L : idem | — | `textes/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4/` | récits courts : d1 371 tokens, d6 275 (la région mesurée déborde dans le tour utilisateur), d4 512 |
| 25/11 04:53 | 328 | L : idem | récits du modèle (d1, d4, d6) | `20261125-045343-…-l-nemotron-lightning-nvfp4-sglang.json` | étape L, premier serveur |
| 27/11 16:13 | 332 | L : idem, `no_buffer` (avec `--disable-overlap-schedule`), graphes CUDA | récits du modèle | `20261127-161321-…-l2-nemotron-lightning-nvfp4-sglang-nobuffer.json` | étape L, second serveur |
| 27/11 16:24 | 334 | L : idem, `--disable-radix-cache`, une requête à la fois | récits du modèle | `…-l3-nemotron-lightning-nvfp4-sglang-sanscache.json` | étape L, contrôle : tout est calculé à froid |
| 27/11 17:10 | 337 | M : SGLang 0.5.23, gpt-oss-20b, `--moe-runner-backend marlin`, attention `triton` | — | — | `serveur_info.py` : poids 13,9 Go, 247 220 tokens de cache |
| 27/11 17:14 | 341 | M : idem | — | `textes/gpt-oss-20b/` | récits : le modèle raisonne en anglais (canal « analysis ») ; mesurés tels quels |
| 27/11 17:16 | 342 | M : idem | récits du modèle (d1, d4, d6) | `20261127-171619-gpt-oss-20b-m-gpt-oss-20b-marlin-sglang.json` | étape M |
| 27/11 18:07 | 345, 346 | N : Muse Glimmer 30B INT4, `--kv-cache-dtype nvfp4 --disable-hybrid-swa-memory` | — | — | démarre (615 616 tokens), puis s'arrête à la première requête : FlashInfer ne sait pas calculer les couches à fenêtre glissante avec ce cache |
| 27/11 18:45 | 348 | N : Ministral 3 14B, `--kv-cache-dtype nvfp4`, `correctif_fp4.py` | — | — | `serveur_info.py` : 250 944 tokens de cache (73 723 en bf16) |
| 27/11 18:45 | 349 | N : idem | récits du modèle (étape K) | `20261127-185455-…-n-ministral-14b-kv-nvfp4-sglang.json` | étape N |
| 27/11 19:05 | — | O : `gratex/mistral-small-3.2-24b-Instruct-GPTQ-W4A16` | — | — | ne se charge pas : tokeniseur défectueux, puis noms de poids du projecteur au format de Mistral |
| 27/11 19:13 | 350 | O : `RedHatAI/Mistral-Small-3.1-24B-Instruct-2503-quantized.w4a16`, `--kv-cache-dtype nvfp4`, `correctif_fp4.py` | — | — | `serveur_info.py` : poids 13,7 Go, 281 792 tokens de cache |
| 27/11 19:20 | 354 | O : idem | — | `textes/Mistral-Small-3.1-24B-Instruct-2503-quantized.w4a16/` | récits |
| 27/11 19:23 | 355 | O : idem | récits du modèle | `…-o-mistral-small-3.1-w4a16-kv-nvfp4-sglang.json` | étape O ; 17 minutes |
| 27/11 19:52 | 359 | O : idem, plus `correctif_marlin.py` | récits du modèle | `…-o2-mistral-small-3.1-w4a16-kv-nvfp4-marlin-ordre-fixe.json` | étape O, second serveur ; 20 minutes |
| 27/11 21:41 | 366 à 368 | P : `RedHatAI/Qwen3.8-27B-INT4`, `--kv-cache-dtype nvfp4`, `correctif_fp4.py` | récits du modèle | `20261127-220221-…-p-qwen3.8-27b-int4-kv-nvfp4-sglang.json` | 268 864 tokens ; calcul faux (voir l'étape P) |
| 27/11 22:02 | 369 | P : idem | récits de C4 (d1, d6), sans la variante sous charge | `20261127-221526-…-p-controle-textes-c4.json` | contrôle contre C4 |
| 27/11 22:28 | 370, 371 | P : idem, cache en `fp8_e4m3`, sans correctif | récits de C4 (d1, d6) | `20261127-224106-…-p2-controle-textes-c4-int4-kv-fp8.json` | 168 049 tokens ; calcul juste |
| 24/11 03:03 | 243 à 245 | J : idem | — | `exps/sglang_lot/results/…-032405.json` et précédents | `sglang_lot/bench.py`, 2, 4 et 5 participants (`exps/sglang_lot/README.md`) |
| 24/11 03:33 | 246, 247 | J, `--swa-full-tokens-ratio 0.35` | — | `exps/sglang_lot/results/20261124-033644.json` | 194 170 tokens globaux, 67 959 de fenêtre ; 5 × 30 000 : 4 lots sur 10 recalculent un tronc |
| 24/11 03:45 | 248, 249 | J, `--swa-full-tokens-ratio 0.35 --language-model-only` | — | `exps/sglang_lot/results/20261124-034705.json` | poids 17,6 Go, cache 8,9 Go ; 349 403 tokens globaux, 122 291 de fenêtre ; 5 × 30 000 : lots de 268 à 321 ms, aucun recalcul |

## Résultats

### Étape A : configuration de référence (23 novembre 2026)

SGLang 0.5.23, commande de référence de `doc/serveurs.md` ; SGLang a choisi
seul le backend d'attention `triton`. Jobs 206 (prompts) et 208 (récits).

Récits (tour du modèle), trois textes réunis, 120 positions :

| Variante | Δ moyen | \|Δ\| moyen | p95 | max | VT moyenne | bascules |
|---|---|---|---|---|---|---|
| chaud | +0,033 ± 0,019 | 0,095 | 0,48 | 0,97 | 0,058 | 10 |
| coupure-64 | +0,017 ± 0,022 | 0,110 | 0,61 | 1,46 | 0,073 | 10 |
| coupure-1024 | +0,021 ± 0,020 | 0,107 | 0,67 | 0,93 | 0,075 | 6 |
| coupure-2048 | 0 | 0 | 0 | 0 | 0 | 0 |
| avant-40 | +0,027 ± 0,030 | 0,132 | 0,84 | 1,91 | 0,078 | 11 |
| morceaux-40 | +0,030 ± 0,023 | 0,115 | 0,72 | 1,24 | 0,074 | 13 |
| charge-chaud | +0,012 ± 0,022 | 0,116 | 0,66 | 1,17 | 0,077 | 12 |
| entrees | +0,027 ± 0,017 | 0,082 | 0,48 | 1,12 | 0,057 | 7 |

Et `charge-chaud/chaud` (même état du cache, requêtes voisines seules) :
\|Δ\| moyen 0,07 à 0,10, VT moyenne 0,05 à 0,07 selon le texte.

Prompts (tour utilisateur) : \|Δ\| moyen de 1,1 à 1,8 et 25 à 40 % de
bascules pour toutes les variantes, `charge-chaud/chaud` compris : hors du
domaine du modèle, tout bouge beaucoup plus. Décisions : celle de Vera
(`d6-vera-parole`, « Très » à 0,70 à froid) tombe à 0,36 avec `avant-200`
(VT 0,35) et bouge autant sous la seule charge (`charge-chaud/chaud`, VT
0,30) ; celles de Walter et de Vera en D4, sûres à 1,00, ne bougent pas.

Lecture :

- **Le calcul n'est pas faux.** L'écart moyen est nul aux erreurs près (au
  plus 1,7 erreur type, et plutôt positif) ; il ne dépend pas de la distance
  à la coupure ; `coupure-2048` coïncide au bit près avec le calcul à froid,
  prérempli en deux morceaux de 2 048 : reprendre un préfixe du cache et
  enchaîner deux morceaux donnent exactement le même calcul. Rien ne désigne
  la fenêtre glissante ni un défaut du cache (H2 improbable).
- **Le cache n'a rien de particulier.** Changer seulement les requêtes
  voisines, à état du cache égal, écarte autant que changer l'état du cache :
  toute perturbation du calcul donne cette ampleur. Mieux gérer le cache dans
  jidar n'y changerait rien.
- **Mais le bruit est très fort.** Environ 0,1 en moyenne, 0,5 à 0,8 au 95e
  centile, jusqu'à 1,9, et le token préféré change sur 8 % des positions ;
  avec Gemma 4 12B en bf16, le ticket SGLang voyait 0,001 au premier token.
  C'est H1 : un bruit d'arrondi normal, amplifié environ cent fois. Reste à
  savoir par quoi : la quantification NVFP4 des experts, le cache en fp8, les
  noyaux de SGLang, ou Gemma 4 lui-même (étapes B à D).

### Étape B1 : cache en bf16 (23 novembre 2026)

Même serveur, `--kv-cache-dtype bfloat16` (job 209). Récits, trois textes
réunis, 120 positions :

| Variante | Δ moyen | \|Δ\| moyen | p95 | max | VT moyenne | bascules |
|---|---|---|---|---|---|---|
| chaud | -0,021 ± 0,020 | 0,091 | 0,52 | 1,28 | 0,056 | 10 |
| coupure-1024 | -0,036 ± 0,026 | 0,119 | 0,71 | 2,04 | 0,071 | 8 |
| avant-40 | -0,028 ± 0,028 | 0,123 | 0,66 | 2,05 | 0,075 | 7 |
| morceaux-40 | -0,032 ± 0,026 | 0,127 | 0,95 | 1,12 | 0,079 | 9 |
| charge-chaud | -0,019 ± 0,025 | 0,126 | 0,59 | 1,59 | 0,083 | 7 |

`charge-chaud/chaud` : \|Δ\| moyen 0,10 à 0,14. Et le calcul à froid en bf16
contre celui en fp8 (`compare.py`, A contre B1) : \|Δ\| moyen 0,09 à 0,11,
1 à 6 bascules sur 40.

Lecture : **le cache en fp8 n'est pas l'amplificateur.** Le bruit est le
même qu'en fp8, et l'erreur de quantification du cache elle-même se noie dans
ce bruit. (Sur la question jouet de `exps/cache_probas/`, le fp8 semblait
amplifier : une seule question presque à égalité ne suffisait pas à le
mesurer.)

### Étape C1 : Qwen3.6-35B-A3B NVFP4 (23 novembre 2026)

Commande de `doc/serveurs.md` (job 211) : experts quantifiés en NVFP4 comme
Gemma 4, même noyau d'experts (`flashinfer_cutlass`), mais une autre
architecture (couches à état récurrent et couches d'attention complète, pas
de fenêtre glissante) et un autre backend d'attention (`flashinfer`). Ses
récits ont été écrits par lui (job 210).

Particularités :

- SGLang ne met en cache les états récurrents de ce modèle qu'à des
  multiples de 64 tokens (`extra_buffer_lazy`) : les tokens repris du cache
  ne suivent pas exactement les variantes (colonne `cache` : « écarts »).
  Les états du cache diffèrent quand même d'une variante à l'autre, ce qui
  suffit à la mesure.
- Le récit de `d6` ne fait que 113 tokens (Qwen reste dans son rôle de MJ) :
  la région mesurée déborde dans le tour utilisateur, il est écarté. Sur ce
  texte, deux calculs à froid successifs ont donné des décisions différentes
  (VT 0,04) : premier cas de calcul à froid non reproductible, à surveiller.

Récits `d1` et `d4`, 40 positions chacun :

| Variante | \|Δ\| moyen | p95 | max | bascules (d1 ; d4) |
|---|---|---|---|---|
| chaud | 0,106 ; 0,109 | 0,79 ; 0,51 | 0,89 ; 0,76 | 1 ; 4 |
| coupure-1024 | 0,112 ; 0,142 | 0,51 ; 0,60 | 0,51 ; 1,10 | 4 ; 5 |
| avant-40 | 0,070 ; 0,123 | 0,31 ; 0,69 | 0,57 ; 0,75 | 2 ; 4 |
| morceaux-40 | 0,127 ; 0,135 | 0,53 ; 0,68 | 0,54 ; 0,84 | 2 ; 3 |
| charge-chaud/chaud | 0,107 ; 0,113 | 0,50 ; 0,60 | 1,03 ; 0,64 | 3 ; 5 |

Écarts moyens signés : nuls aux erreurs près (au plus 1,2 erreur type) ;
`coupure-2048` coïncide encore au bit près avec le calcul à froid. Décisions
après le texte entier : celle de `d1` (« de » contre « d' ») passe de 0,59 à
0,90 avec `chaud`, et bouge sous la seule charge (VT 0,23) ; celle de `d4`
bouge de 0,1 à 0,24 en VT.

Lecture : **le même bruit qu'avec Gemma 4, sur un modèle d'une autre
architecture.** L'amplificateur n'est pas propre à Gemma 4 (ni à sa fenêtre
glissante, ni au backend `triton`). Restent en commun : les experts en
NVFP4 (poids et activations) et leur noyau dans SGLang, et la carte (SM120).
Il manque surtout une base de comparaison sur la même machine : le chiffre
de 0,001 vient d'un autre serveur, d'une autre carte et d'une autre mesure.
C'est l'objet de C2 (Gemma 4 dense en bf16, même serveur, même mesure).

### Étape C2 : Gemma 4 12B dense en bf16 (23 novembre 2026)

`google/gemma-4-12B-it`, ni quantification ni experts, cache en bf16 ;
même serveur (SGLang 0.5.23, backend `triton` choisi seul), même carte, même
mesure (jobs 212 et 213) :

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path google/gemma-4-12B-it `
    --trust-remote-code `
    --context-length 16384 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.88 `
    --host 0.0.0.0 --port 30000
```

Récits `d1` et `d4` (celui de `d6`, 254 tokens, déborde dans le tour
utilisateur : écarté), 40 positions chacun :

| Variante | \|Δ\| moyen | p95 | max | bascules (d1 ; d4) |
|---|---|---|---|---|
| chaud | 0,009 ; 0,009 | 0,066 ; 0,054 | 0,08 ; 0,07 | 0 ; 0 |
| coupure-1024 | 0,010 ; 0,013 | 0,071 ; 0,071 | 0,07 ; 0,15 | 0 ; 0 |
| avant-40 | 0,010 ; 0,010 | 0,065 ; 0,034 | 0,11 ; 0,07 | 0 ; 0 |
| morceaux-40 | 0,012 ; 0,017 | 0,070 ; 0,157 | 0,13 ; 0,19 | 0 ; 0 |
| charge-chaud/chaud | 0,008 ; 0,017 | 0,078 ; 0,146 | 0,08 ; 0,15 | 1 ; 1 |

Décisions : VT au plus 0,002. Écarts signés nuls aux erreurs près ;
`coupure-2048` coïncide au bit près avec le calcul à froid.

Lecture : **sur la même machine, le modèle dense en bf16 a un bruit dix fois
plus faible** que les deux modèles aux experts en NVFP4 (\|Δ\| moyen 0,01
contre 0,1 ; p95 0,03 à 0,16 contre 0,3 à 0,9 ; presque aucune bascule contre
2 à 15 %). L'amplificateur est du côté des modèles à experts quantifiés en
NVFP4, pas de SGLang en général, ni de la carte, ni de Gemma 4.

### Étape D : vLLM, même checkpoint (23 novembre 2026)

vLLM 0.34.0, job 215, mêmes récits que l'étape A
(`textes/Gemma-4-26B-A4B-NVFP4/`, même tokeniseur) :

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  -e VLLM_SERVER_DEV_MODE=1 `
  vllm/vllm-openai:latest `
    --model nvidia/Gemma-4-26B-A4B-NVFP4 `
    --port 30000 `
    --max-model-len 16384 `
    --gpu-memory-utilization 0.88 `
    --max-num-seqs 32 `
    --kv-cache-dtype fp8 `
    --enable-prompt-tokens-details
```

Le token effectif était toujours parmi les 20 meilleurs : aucune position
perdue. vLLM met en cache par blocs : les tokens repris ne suivent pas les
variantes (colonne `cache`), les états du cache diffèrent quand même.

Trois récits réunis, 120 positions :

| Variante | Δ moyen | \|Δ\| moyen | p95 | max | bascules |
|---|---|---|---|---|---|
| froid-bis | +0,032 ± 0,025 | 0,096 | 0,42 | 2,10 | 3 |
| chaud | +0,007 ± 0,028 | 0,115 | 0,63 | 1,87 | 8 |
| coupure-1024 | +0,033 ± 0,034 | 0,125 | 0,65 | 3,17 | 11 |
| avant-40 | +0,006 ± 0,023 | 0,111 | 0,51 | 1,62 | 10 |
| morceaux-40 | +0,000 ± 0,030 | 0,145 | 0,91 | 1,53 | 7 |
| charge-chaud | -0,016 ± 0,026 | 0,124 | 0,68 | 1,60 | 5 |

Décision de `d6` (« semble » contre « est ») : 0,90 à froid, 0,73 avec
`coupure-2048`, et VT 0,11 sous la seule charge. Le calcul à froid de SGLang
(étape A) contre celui de vLLM (`compare.py`) : \|Δ\| moyen de 0,09 à 0,20,
2 à 3 bascules sur 40.

Lecture :

- **vLLM a le même bruit que SGLang**, et les deux s'écartent l'un de l'autre
  de cette même ampleur : le noyau des experts de SGLang n'est pas en cause,
  c'est le calcul de ce modèle quantifié qui amplifie les écarts.
- **vLLM n'est même pas reproductible à froid** : deux calculs successifs,
  cache vidé, seuls sur le serveur, diffèrent (`froid-bis`, \|Δ\| moyen
  0,10, jusqu'à 2,1). SGLang, lui, l'était au bit près. Des noyaux non
  déterministes chez vLLM (sommes dans un ordre variable), sans doute ; non
  vérifié.

### Étape C4 : Qwen3.8-27B NVFP4, dense (23 novembre 2026)

Commande de `doc/serveurs.md` (« Qwen3.8-27B, précision réduite »), jobs 216
et 217 : 27 milliards de paramètres sans experts, couches MLP et couche de
sortie (`lm_head`) en NVFP4, attention en fp8 ; couches à état récurrent mises
en cache par paliers, comme Qwen3.6. Récits écrits par le modèle ; celui de
`d4` (118 tokens) déborde dans le tour utilisateur : écarté.

Récits `d1` et `d6`, 40 positions chacun :

| Variante | \|Δ\| moyen | p95 | max | bascules (d1 ; d6) |
|---|---|---|---|---|
| chaud | 0,039 ; 0,088 | 0,30 ; 0,41 | 0,32 ; 0,56 | 1 ; 4 |
| coupure-1024 | 0,063 ; 0,086 | 0,34 ; 0,49 | 0,80 ; 0,51 | 1 ; 1 |
| avant-40 | 0,059 ; 0,098 | 0,32 ; 0,46 | 0,59 ; 0,74 | 1 ; 3 |
| morceaux-40 | 0,067 ; 0,094 | 0,39 ; 0,39 | 0,43 ; 0,60 | 1 ; 3 |
| charge-chaud/chaud | 0,073 ; 0,089 | 0,42 ; 0,35 | 0,64 ; 0,37 | 1 ; 4 |

Écarts signés nuls aux erreurs près ; `froid-bis` et `coupure-2048`
coïncident au bit près avec le calcul à froid. Décision de fin de `d6`
(« <|im_end|> » contre « Je ») : 0,56 à froid, 0,77 avec `coupure-512`.

Lecture : **un modèle dense quantifié en FP4 est presque aussi bruité que les
modèles à experts** (\|Δ\| moyen 0,04 à 0,11 et p95 0,3 à 0,6, contre 0,1 et
0,3 à 0,9 ; le dense en bf16 : 0,01 et 0,03 à 0,16). Les experts ne sont pas
nécessaires : c'est la quantification en FP4 qui amplifie. (Ce modèle met
aussi sa couche de sortie en FP4, Gemma 4 26B A4B seulement ses experts : les
deux suffisent.)

### Étape E : Gemma 4 26B A4B en W4A16, sur vLLM (23 novembre 2026)

`cyankiwi/gemma-4-26B-A4B-it-AWQ-4bit` (compressed-tensors, poids en 4 bits,
activations en 16 bits), vLLM 0.34.0, mêmes options qu'à l'étape D, mêmes
récits (job 218). Trois récits réunis, 120 positions, face à D (même serveur,
NVFP4) :

| Variante | \|Δ\| moyen E (D) | p95 E (D) | bascules E (D) |
|---|---|---|---|
| froid-bis | 0,080 (0,096) | 0,47 (0,42) | 6 (3) |
| chaud | 0,067 (0,115) | 0,45 (0,63) | 6 (8) |
| coupure-1024 | 0,089 (0,125) | 0,48 (0,65) | 6 (11) |
| avant-40 | 0,075 (0,111) | 0,42 (0,51) | 6 (10) |
| morceaux-40 | 0,064 (0,145) | 0,34 (0,91) | 6 (7) |
| charge-chaud | 0,067 (0,124) | 0,35 (0,68) | 7 (5) |

Décisions : VT au plus 0,013 en moyenne sur les textes (D : jusqu'à 0,06).

Lecture : **sur vLLM, le W4A16 réduit le bruit d'environ un tiers, pas d'un
facteur dix.** Mais vLLM n'est pas reproductible à froid (`froid-bis` : 0,08,
autant que les variantes de cache) : une partie du bruit, peut-être la plus
grande, vient de vLLM lui-même, et aucun modèle en bf16 n'y a été mesuré pour
le savoir. La même mesure sur SGLang (reproductible, et serveur de jidar)
aurait tranché, mais SGLang 0.5.23 ne sert pas ce modèle en W4A16 (journal) :
reste à mesurer le bruit propre de vLLM avec Gemma 4 12B en bf16 (étape E2).

### Étape E2 : Gemma 4 12B en bf16, sur vLLM (23 novembre 2026)

Commande de l'étape D avec `--model google/gemma-4-12B-it`, sans
`--kv-cache-dtype` (cache en bf16) ; récits du 12B, ceux de C2 (job 219).
Récits `d1` et `d4` (`d6`, trop court, écarté) :

| Variante | \|Δ\| moyen (d1 ; d4) | p95 | bascules |
|---|---|---|---|
| froid-bis | 0 ; 0 | 0 ; 0 | 0 ; 0 |
| chaud | 0,007 ; 0,009 | 0,055 ; 0,073 | 0 ; 0 |
| coupure-1024 | 0,006 ; 0,009 | 0,049 ; 0,075 | 0 ; 0 |
| avant-40 | 0,010 ; 0,018 | 0,049 ; 0,104 | 0 ; 2 |
| morceaux-40 | 0,008 ; 0,015 | 0,051 ; 0,072 | 0 ; 1 |
| charge-chaud/chaud | 0,005 ; 0,018 | 0,035 ; 0,072 | 0 ; 1 |

Lecture : **sans quantification, vLLM est aussi calme que SGLang** (C2 :
0,01), **et reproductible à froid**. Son défaut de reproductibilité vient des
noyaux des modèles quantifiés (NVFP4, W4A16), pas de vLLM en général. Donc les
0,07 du W4A16 (étape E) viennent bien du modèle : Gemma 4 26B A4B reste
bruité même avec des activations en 16 bits. Les experts amplifient donc
aussi, par leur routage (choisir 8 experts sur 128 est discontinu) ou par
leur noyau quantifié ; l'arrondi des activations en FP4 n'est pas le seul
amplificateur.

### Étape F : Gemma 4 31B QAT W4A16, sur vLLM (23 novembre 2026)

`google/gemma-4-31B-it-qat-w4a16-ct` : checkpoint officiel de Google, entraîné
pour la quantification, poids en 4 bits, activations en 16 bits, dense. vLLM
0.34.0, commande de l'étape E2 avec ce modèle (cache en bf16). Jobs 220
(récits écrits par le modèle) et 221. Récits `d1` et `d4` (`d6`, 198 tokens,
écarté) :

| Variante | \|Δ\| moyen (d1 ; d4) | p95 | bascules |
|---|---|---|---|
| froid-bis | 0 ; 0 | 0 ; 0 | 0 ; 0 |
| chaud | 0,006 ; 0,003 | 0,049 ; 0,008 | 1 ; 0 |
| coupure-1024 | 0,009 ; 0,013 | 0,054 ; 0,088 | 1 ; 0 |
| avant-40 | 0,003 ; 0,005 | 0,028 ; 0,050 | 0 ; 0 |
| morceaux-40 | 0,005 ; 0,009 | 0,040 ; 0,054 | 0 ; 0 |
| charge-chaud/chaud | 0,009 ; 0,005 | 0,032 ; 0,034 | 1 ; 0 |

Décisions : VT au plus 0,03. Écarts signés nuls aux erreurs près.

Lecture : **un modèle dense dont seuls les poids sont en 4 bits est aussi
calme qu'un modèle dense en bf16** (0,003 à 0,013, presque aucune bascule), et
vLLM est reproductible à froid avec lui. Ce candidat tient le critère de
stabilité ; restent la capacité, la vitesse (le calcul est lent : 23 minutes
pour cette mesure, contre 5 pour Gemma 4 26B A4B) et la qualité de jeu.

### Étape G : Gemma 4 12B QAT W4A16, sur vLLM (24 novembre 2026)

`google/gemma-4-12B-it-qat-w4a16-ct`, vLLM 0.34.0, commande de l'étape F
avec ce modèle ; vLLM annonce 139 583 tokens de cache (bf16,
`--max-model-len 16384`). Mesuré sur les récits du 12B en bf16 (`d1`, `d4`),
pour comparer aux étapes C2 et E2 sur les mêmes textes (job 222) :

| Variante | \|Δ\| moyen | p95 | max | bascules (sur 80) |
|---|---|---|---|---|
| froid-bis | 0 | 0 | 0 | 0 |
| chaud | 0,010 | 0,074 | 0,16 | 2 |
| coupure-1024 | 0,014 | 0,077 | 0,14 | 2 |
| avant-40 | 0,013 | 0,077 | 0,09 | 1 |
| morceaux-40 | 0,015 | 0,073 | 0,14 | 1 |
| charge-chaud | 0,012 | 0,072 | 0,10 | 0 |

Lecture : **calme, comme le 12B en bf16 (E2 : 0,006 à 0,018) et le 31B QAT**,
reproductible à froid. Le calcul à froid du QAT s'écarte de celui du bf16 de
0,13 à 0,27 en moyenne (5 à 6 bascules sur 40) : c'est la différence entre
les deux modèles, pas du bruit ; elle penche contre le QAT (token effectif en
tête 85 à 88 % du temps contre 97 à 100 %), mais ces récits ont été écrits par
le bf16, qui reconnaît ses propres choix : la qualité se jugera sur
`exps/qualite_jeu/`.

### Étape H : Gemma 4 12B en bf16 sur SGLang, cache en fp8 (24 novembre 2026)

SGLang ne charge pas le checkpoint QAT de l'étape G (journal). Même modèle
qu'à l'étape C2, mais avec la configuration visée pour jidar : cache en fp8,
contexte de 65 536, ordonnancement par priorités (jobs 223 à 225) :

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path google/gemma-4-12B-it `
    --trust-remote-code `
    --kv-cache-dtype fp8_e4m3 `
    --swa-full-tokens-ratio 0.15 `
    --radix-eviction-policy slru `
    --enable-priority-scheduling `
    --disable-priority-preemption `
    --schedule-low-priority-values-first `
    --max-running-requests 32 `
    --context-length 65536 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.88 `
    --host 0.0.0.0 --port 30000
```

**Capacité.** Poids : 23,7 Go ; cache : 2,63 Go, soit 86 172 tokens dans la
réserve globale et 12 925 dans celle des fenêtres glissantes. Ces deux chiffres
donnent, à 2,63 Go, environ 8 Kio par token global et 160 Kio par token de
fenêtre (cache en fp8), ce qui confirme l'estimation tirée de la
configuration. En baissant `--swa-full-tokens-ratio`, la réserve globale
grandit au prix des fenêtres : environ 115 000 tokens à 0,10, 157 000 à 0,06,
172 000 à 0,05. Vérifié à 0,06 (job 226) : 156 113 tokens globaux, 9 366 de
fenêtre. Mais à cinq participants, cette fenêtre ne garde pas les contextes :
chaque lot les recalcule et dure 10 s (`exps/sglang_lot/README.md`).

**Bruit**, sur les mêmes récits qu'à l'étape C2 (`d1`, `d4`) :

| Variante | \|Δ\| moyen | p95 | max | bascules (sur 80) |
|---|---|---|---|---|
| froid-bis | 0 | 0 | 0 | 0 |
| chaud | 0,029 | 0,181 | 0,60 | 5 |
| coupure-1024 | 0,026 | 0,112 | 0,73 | 2 |
| avant-40 | 0,043 | 0,213 | 0,70 | 4 |
| morceaux-40 | 0,048 | 0,340 | 0,64 | 5 |
| charge-chaud | 0,037 | 0,172 | 0,42 | 3 |

`coupure-2048` coïncide au bit près avec le calcul à froid ; décisions : VT
au plus 0,013.

Lecture : **le cache en fp8 triple le bruit du 12B** (0,03 à 0,05 contre
0,009 à 0,017 à l'étape C2, cache en bf16), sans biais. Sur les modèles en
NVFP4, le cache en bf16 n'avait presque rien changé (étape B1) : le bruit de la
quantification y couvrait celui du cache. Le 12B reste deux à trois fois plus
calme que les modèles en NVFP4 (0,1), avec 2 à 6 % de bascules.

### Étape I : Gemma 4 12B en FP8, sur SGLang (24 novembre 2026)

Le checkpoint bf16 de l'étape C2, quantifié en FP8 par SGLang au chargement
(`--quantization fp8` : poids et activations en 8 bits), cache en bf16 ;
commande de l'étape H avec `--quantization fp8` à la place de
`--kv-cache-dtype fp8_e4m3` (jobs 235 à 239). Poids : 13,7 Go ; cache :
12,7 Go, soit 207 765 tokens globaux et 31 164 de fenêtre.

| Variante | \|Δ\| moyen | p95 | max | bascules (sur 80) |
|---|---|---|---|---|
| froid-bis | 0 | 0 | 0 | 0 |
| chaud | 0,064 | 0,412 | 1,01 | 6 |
| coupure-1024 | 0,091 | 0,706 | 0,94 | 5 |
| avant-40 | 0,090 | 0,457 | 1,37 | 7 |
| morceaux-40 | 0,071 | 0,343 | 1,01 | 5 |
| charge-chaud | 0,074 | 0,592 | 0,84 | 4 |

`coupure-2048` coïncide au bit près avec le calcul à froid.

Lecture : **les activations en 8 bits amplifient presque autant que celles en
4 bits** (0,06 à 0,09, contre 0,1 en NVFP4 et 0,01 en bf16). Avec
`compare.py`, le calcul à froid s'écarte de celui du bf16 (étape C2) de 0,05 à
0,12 ; pour comparaison, SGLang et vLLM, tous deux en bf16 (étapes C2 et E2),
s'accordent à 0,014 près.

### Étape J : Muse Glimmer 30B INT4, sur SGLang (24 novembre 2026)

`RedHatAI/Muse-Glimmer-30B-INT4` : Muse Glimmer 30B (Meta, dense, trois
couches à fenêtre glissante de 2 048 tokens pour une globale, 2 têtes de clés
et valeurs), poids en INT4 (GPTQ, W4A16, compressed-tensors), activations en
16 bits ; cache en bf16 (jobs 240 à 245) :

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path RedHatAI/Muse-Glimmer-30B-INT4 `
    --trust-remote-code `
    --swa-full-tokens-ratio 0.15 `
    --radix-eviction-policy slru `
    --enable-priority-scheduling `
    --disable-priority-preemption `
    --schedule-low-priority-values-first `
    --max-running-requests 32 `
    --context-length 65536 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.88 `
    --host 0.0.0.0 --port 30000
```

Poids : 21,4 Go (tour de vision comprise) ; cache : 4,9 Go, soit 274 516 tokens
globaux et 41 177 de fenêtre. Le modèle raisonne avant de répondre, et son
modèle de conversation n'a pas d'option pour l'éviter : une réponse directe
commence par `<|start|>assistant to=user<|message|>`, un raisonnement par
`<|start|>assistant to=self<|message|>`. Les récits de `d4` et `d6` sont donc
des raisonnements en anglais, écrits par le modèle : ils servent quand même à
mesurer le bruit.

Trois récits, 120 positions :

| Variante | \|Δ\| moyen | p95 | max | bascules (sur 120) |
|---|---|---|---|---|
| froid-bis | 0,009 | 0,038 | 0,10 | 1 |
| chaud | 0,010 | 0,054 | 0,12 | 2 |
| coupure-1024 | 0,012 | 0,049 | 0,20 | 2 |
| coupure-2048 | 0,009 | 0,038 | 0,06 | 1 |
| avant-40 | 0,010 | 0,044 | 0,17 | 1 |
| morceaux-40 | 0,016 | 0,053 | 0,22 | 2 |
| charge-chaud | 0,016 | 0,055 | 0,18 | 3 |

Décisions : VT au plus 0,012 ; écarts signés nuls aux erreurs près.

Lecture : **calme, comme Gemma 4 12B en bf16** (0,009 à 0,016). Seule
différence : deux calculs à froid ne coïncident pas (`froid-bis` : 0,009), et
`coupure-2048` ne coïncide pas au bit près avec le calcul à froid ; le plancher
du bruit est ici celui des noyaux eux-mêmes (sommes dans un ordre variable,
sans doute dans les produits matriciels en INT4), et l'état du cache n'y ajoute
presque rien.

### Étape K : Ministral 3 14B Instruct, sur SGLang (25 novembre 2026)

`mistralai/Ministral-3-14B-Instruct-2512` : dense, sans fenêtre glissante
(environ 160 Kio de cache par token en bf16). Le checkpoint est annoncé en
FP8, mais SGLang 0.5.23 le charge sans quantification (26,6 Go de poids) :
73 723 tokens de cache, sous le minimum de 110 000 du cahier des charges.

| Variante | |Δ| moyen | p95 | max | VT moyenne |
|---|---|---|---|---|
| froid-bis | 0,000 | 0,00 | 0,00 | 0,000 |
| chaud | 0,026 | 0,11 | 0,27 | 0,023 |
| coupure-64 | 0,049 | 0,20 | 0,49 | 0,033 |
| coupure-512 | 0,042 | 0,21 | 0,31 | 0,030 |
| coupure-2048 | 0,000 | 0,00 | 0,00 | 0,000 |
| avant-40 | 0,036 | 0,18 | 0,28 | 0,026 |
| morceaux-40 | 0,045 | 0,26 | 0,41 | 0,032 |
| charge-chaud | 0,041 | 0,22 | 0,25 | 0,030 |

Lecture : reproductible à froid au bit près, mais **un bruit intermédiaire**
selon l'état du cache (0,02 à 0,05) : deux à trois fois celui de Muse
Glimmer ou de Gemma 4 12B en bf16, moitié moins que les modèles en NVFP4.

### Étape L : Nemotron 3.5 Lightning 30B-A3B, sur SGLang (25 et 27 novembre 2026)

Hybride : couches Mamba-2 (morceaux de 128 tokens), couches d'experts et
quelques couches d'attention. Export officiel NVFP4 : experts en 4 bits sur
les poids seuls, servis par le noyau Marlin ; projections Mamba en fp8. Deux
serveurs : stratégie de cache des états `extra_buffer_lazy` (travail 328),
puis `no_buffer` (travail 332). |Δ| moyen, d1 ; d4 :

| Variante | `extra_buffer_lazy` | `no_buffer` | sans cache, une requête à la fois |
|---|---|---|---|
| froid-bis | 0,17 ; 0,14 | 0,13 ; 0,20 | 0,20 ; 0,16 |
| chaud | 0,70 ; 0,76 | 0,22 ; 0,14 | 0,22 ; 0,17 |
| coupure-2048 | 0,22 ; 0,17 | 0,20 ; 0,11 | 0,25 ; 0,18 |
| avant-40 | 0,71 ; 0,75 | 0,89 ; 0,75 | 0,22 ; 0,15 |
| morceaux-40 | 0,86 ; 0,80 | 1,11 ; 0,84 | 0,13 ; 0,16 |
| charge-chaud/chaud | 0,35 ; 0,30 | 1,20 ; 0,87 | 0,19 ; 0,19 |

Le troisième serveur (travail 334, contrôle) calcule tout à froid : toutes les
variantes y retombent au bruit du calcul à froid (0,13 à 0,26, écarts signés
nuls aux erreurs près), et les décisions restent celles du froid.

Lecture :

- **Calcul à froid non reproductible** : deux calculs identiques, sans
  cache, s'écartent de 0,13 à 0,20, avec des bascules. Cause probable : le
  noyau Marlin des experts, qui accumule dans un ordre variable.
- **Calcul faux quand il reprend un état** : quand la suite d'un texte est
  calculée à partir d'un état du cache pris à une position quelconque
  (avant-40, morceaux-40), ou dans un lot avec d'autres requêtes
  (charge-chaud), la décision change de nature et non de quelques
  centièmes. Sur d4, à froid : l'espace à 0,53 ; en morceaux-40 :
  « </think> » à 0,61, la fin de tour à 0,12. Écarts moyens signés de
  ±0,2 à 0,8, loin du bruit. Même famille que le bogue de SGLang sur les
  états Mamba-2 quand les longueurs ne tombent pas sur des multiples des
  morceaux (`_init_track_ssm_indices`, août 2026), visiblement pas corrigé
  pour ce chemin dans la version 0.5.23 ; la stratégie de cache n'y change rien.

Le participant reprend sans cesse des états et groupe ses requêtes : ce
serveur est inutilisable pour JIDAR. La partie du travail 326 (décousue)
s'est jouée sur ces contextes faussés : elle ne dit rien de la qualité du
modèle.

### Étape M : gpt-oss-20b, sur SGLang (27 novembre 2026)

Experts en MXFP4 calculés avec des activations en bf16 (noyau Marlin ; le noyau
par défaut sur SM120 quantifie les activations en MXFP8, `triton_kernel` ne
démarre pas), attention `triton`, cache en bf16. Tous textes réunis :

| Variante | \|Δ\| moyen | p95 | VT moyenne |
|---|---|---|---|
| froid-bis | 0,021 | 0,09 | 0,011 |
| chaud | 0,018 | 0,10 | 0,010 |
| coupure-64 | 0,028 | 0,13 | 0,013 |
| coupure-512 | 0,029 | 0,09 | 0,012 |
| avant-40 | 0,023 | 0,10 | 0,013 |
| morceaux-40 | 0,030 | 0,14 | 0,013 |
| charge-chaud | 0,027 | 0,13 | 0,013 |

Lecture : **calme**, du niveau de Muse Glimmer, mieux que Ministral. Le calcul
à froid n'est pas reproductible au bit près (0,02, sans doute le noyau Marlin),
mais l'état du cache n'ajoute presque rien à ce bruit de fond, et les écarts
signés restent nuls aux erreurs près.

### Étape N : cache en NVFP4, Ministral 3 14B sur SGLang (27 novembre 2026)

Question : un cache en 4 bits (NVFP4 : 4 bits par valeur, une échelle en FP8
pour 16 valeurs) quadruple à peu près la capacité ; combien de bruit
ajoute-t-il ? Sur une RTX 5090, SGLang 0.5.23 le calcule par FlashInfer au
préremplissage (cache décompressé en FP8) et par `trtllm_mha` au décodage. Ce
chemin ne sert que les modèles sans fenêtre glissante ni « sinks » :

- gpt-oss-20b : refusé au démarrage (ses sinks exigent `triton`, `trtllm_mha`,
  `fa3` ou `fa4` au préremplissage) ;
- Muse Glimmer : la mémoire séparée des couches à fenêtre glissante ne sait
  pas créer ce cache (`--disable-hybrid-swa-memory` contourne), puis
  FlashInfer refuse de calculer ces couches avec lui ;
- Ministral 3 14B : le chargement des échelles du cache cherche les couches
  un niveau trop haut ; `correctif_fp4.py` corrige la ligne dans le
  conteneur, avant le serveur :

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 -e HF_TOKEN `
  -v hf-cache:/root/.cache/huggingface `
  -v sglang-cache:/root/.cache/sglang `
  -v "${PWD}\exps\cache_ecarts:/exp" `
  --entrypoint bash lmsysorg/sglang:latest `
  -c 'python3 /exp/correctif_fp4.py && exec sglang serve --model-path mistralai/Ministral-3-14B-Instruct-2512 --kv-cache-dtype nvfp4 --radix-eviction-policy slru --enable-priority-scheduling --disable-priority-preemption --schedule-low-priority-values-first --max-running-requests 32 --context-length 65536 --chunked-prefill-size 2048 --mem-fraction-static 0.88 --host 0.0.0.0 --port 30000'
```

Capacité : 250 944 tokens, contre 73 723 avec le cache en bf16 (étape K).
Mêmes récits qu'à l'étape K, tous textes réunis, \|Δ\| moyen :

| Variante | cache bf16 (K) | cache NVFP4 (N) |
|---|---|---|
| froid-bis | 0 | 0 |
| chaud | 0,026 | 0,056 |
| coupure-64 | 0,049 | 0,062 |
| coupure-512 | 0,042 | 0,054 |
| coupure-1024 | 0,018 | 0,055 |
| avant-40 | 0,036 | 0,052 |
| morceaux-40 | 0,045 | 0,054 |
| charge-chaud | 0,041 | 0,057 |

Calcul à froid, cache bf16 contre cache NVFP4 (`compare.py`, la déformation
due au cache en 4 bits lui-même) : \|Δ\| moyen 0,044 à 0,065 selon le texte,
écart signé de -0,01 à -0,02 (une à deux erreurs types).

Lecture : le cache en 4 bits **multiplie la capacité par 3,4 et le bruit
par 1,2 à 3** (0,05 à 0,06 en moyenne, contre 0,02 à 0,05) ; reproductible à
froid au bit près, écarts signés nuls aux erreurs près. Il reste deux fois
moins bruité que Gemma 4 26B A4B en NVFP4 (environ 0,1). Le temps réel avec
ce cache n'est pas mesuré.

### Étape O : Mistral Small 3.1 24B W4A16, cache en NVFP4 (27 novembre 2026)

Commande : `doc/serveurs.md`, « Essai : Mistral Small 3.1 24B ». Capacité :
281 792 tokens. Tous textes réunis :

| Variante | \|Δ\| moyen | p95 | VT moyenne |
|---|---|---|---|
| froid-bis | 0,083 | 0,34 | 0,047 |
| chaud | 0,104 | 0,43 | 0,062 |
| coupure-64 | 0,075 | 0,31 | 0,051 |
| coupure-2048 | 0,085 | 0,30 | 0,055 |
| avant-40 | 0,108 | 0,50 | 0,063 |
| morceaux-40 | 0,095 | 0,48 | 0,061 |
| charge-chaud | 0,095 | 0,50 | 0,061 |

Lecture : **bruité** (0,08 à 0,11, comme les modèles en NVFP4), et le calcul à
froid n'est pas reproductible (froid-bis : 0,083) ; l'état du cache n'ajoute
presque rien à ce bruit de fond. Ministral, sur le même chemin de cache en
NVFP4, était reproductible au bit près : la différence vient des poids en
4 bits. Piste : les noyaux Marlin de SGLang 0.5.23 additionnent par
additions atomiques, dans un ordre variable, les morceaux des couches aux
sorties étroites (projections des clés et valeurs : 1 024 sorties) ; le test
censé désactiver cette voie ne s'exécute jamais (`if not True:`).
`correctif_marlin.py` la désactive (travail 359) : **rien ne change**
(froid-bis 0,085, chaud 0,104, morceaux-40 0,104). Les additions atomiques
ne sont donc pas la cause, ou pas la seule ; la source du calcul à froid non
reproductible reste inconnue.

### Étape P : Qwen3.8-27B W4A16, sur SGLang (27 novembre 2026)

`RedHatAI/Qwen3.8-27B-INT4` : poids en int4 (groupes de 128), activations en
16 bits ; 17,6 Go de poids, contre 20,1 pour l'export NVFP4 de l'étape C4.

**Avec le cache en NVFP4 (travaux 366 à 369), le calcul est faux.** 268 864
tokens de cache, mais \|Δ\| moyen de 0,26 à 0,39 entre variantes, et, sur
les récits de C4, le calcul à froid s'écarte de celui de C4 de 2,1 à 2,5 en
log-probabilité, toujours vers le bas (les tokens du texte deviennent environ
dix fois moins probables). Le modèle lit un contexte abîmé : à la question
`<agir>`, il répond en anglais sur un transcript « garbled ». Avec un cache en
fp8, le même modèle calcule juste (ci-dessous) : c'est le cache en NVFP4 qui
ne marche pas pour ce modèle hybride dans SGLang 0.5.23 (il marchait pour
Ministral, à attention ordinaire, étape N).

**Avec le cache en fp8** (commande de `doc/serveurs.md`, « Qwen3.8-27B
W4A16 ») : 168 049 tokens. Récits de C4, `--sans-charge` :

| Variante | \|Δ\| moyen (d1 ; d6) | C4, NVFP4 (d1 ; d6) |
|---|---|---|
| froid-bis | 0,056 ; 0,097 | 0 ; 0 |
| chaud | 0,047 ; 0,081 | 0,039 ; 0,088 |
| coupure-1024 | 0,058 ; 0,166 | 0,063 ; 0,086 |
| avant-40 | 0,050 ; 0,072 | 0,059 ; 0,098 |
| morceaux-40 | 0,058 ; 0,096 | 0,067 ; 0,094 |

Calcul à froid contre celui de C4 : \|Δ\| moyen 0,10 et 0,19, écart signé
-0,03 et -0,05 (une erreur type) : l'écart ordinaire entre deux
quantifications. Lecture : **calcul juste, bruit du même ordre qu'en NVFP4**
(0,05 à 0,17), mais calcul à froid non reproductible (0,06 à 0,10), comme
pour Mistral Small (étape O) : les poids en 4 bits par Marlin.

## Où en est-on (24 novembre 2026, 3 h 20) : conclusion

1. **Ce n'est pas un bug, ni de SGLang, ni de Gemma 4, ni de leur
   combinaison.** Le calcul est juste : écarts sans biais, sans lien avec la
   place de la coupure ; SGLang reprend le cache exactement comme il enchaîne
   ses morceaux de préremplissage ; vLLM donne les mêmes résultats aux écarts
   d'arrondi près.
2. **Le cache n'a rien de particulier** : toute perturbation du calcul
   (requêtes voisines, autre serveur, cache en bf16 plutôt qu'en fp8) écarte
   autant que l'état du cache. Ce sont les écarts d'arrondi ordinaires d'un
   serveur qui regroupe et découpe les calculs.
3. **Leur ampleur vient de la quantification en NVFP4** : environ 0,1 en
   log-probabilité, et des décisions qui basculent (0,70 contre 0,36 ; 0,56
   contre 0,77), pour les trois modèles en NVFP4 mesurés (Gemma 4 26B A4B et
   Qwen3.6-35B-A3B à experts, Qwen3.8-27B dense ; SGLang comme vLLM), contre
   0,01 pour Gemma 4 12B en bf16 sur la même machine. Arrondir les
   activations sur 4 bits rend le calcul discontinu : un écart d'arrondi
   minuscule fait basculer un arrondi en FP4, et l'écart grossit.
4. **C'est donc le comportement normal de ces modèles quantifiés** : aucun
   serveur ne le corrigera. Un mode déterministe rend le résultat
   reproductible, mais n'en fait qu'une valeur parmi celles que ce bruit
   permet.
5. **Piste W4A16 (étapes E et E2)** : Gemma 4 26B A4B en poids seuls sur
   4 bits ne réduit le bruit que d'un tiers (0,07 contre 0,1), reste non
   reproductible à froid, et ne tourne que sur vLLM (SGLang 0.5.23 ne sert pas
   Gemma 4 en W4A16). Deux amplificateurs se cumulent : l'arrondi des
   activations en FP4, et les experts. Seul un modèle dense sans quantification
   forte (Gemma 4 12B en bf16 : 0,01, sur SGLang comme sur vLLM) est calme.
6. **Étape F** : Gemma 4 31B QAT W4A16, dense aux poids seuls quantifiés, est
   calme aussi (0,003 à 0,013, reproductible à froid sur vLLM). La règle se
   précise : ce sont l'arrondi des activations sur 4 bits et les experts qui
   amplifient, pas les poids en 4 bits.
7. **Étape G** : Gemma 4 12B QAT W4A16 est calme aussi, et sa capacité
   (139 583 tokens annoncés par vLLM en bf16) dépasse le minimum de 3
   participants LLM : c'est le premier candidat qui tient à la fois la
   stabilité et la mémoire.
8. **Étape H** : sur SGLang, le 12B en bf16 ne laisse que 2,6 Go de cache.
   Le cache en fp8 y triple le bruit (0,03 à 0,05), et la mémoire ne suffit
   pas : à 156 000 tokens globaux, la réserve des fenêtres (9 400) ne garde
   pas les contextes de cinq participants, et chaque lot dure 10 s. Cette voie
   est écartée ; reste, pour le 12B, le QAT sur vLLM (étape G).
   Celui-ci garde tous les contextes, mais ne tient pas le temps réel à 30 000
   tokens : 436 ms par lot à 2 participants (budget : 0,5 s), 760 ms à 4
   (`exps/sglang_lot/README.md`) ; le noyau d'attention que vLLM impose à
   Gemma 4 (`TRITON_ATTN`) en est la cause, aucun réglage n'y change rien.
   **Étape I** : quantifié en FP8 au chargement sur SGLang, le 12B a la place
   (207 765 tokens) et des lots rapides, mais il est presque aussi bruité qu'en
   NVFP4 (0,06 à 0,09), génère lentement (35 à 40 tok/s) et perd des contextes
   à 5 participants. Règle complétée : ce sont les activations quantifiées, en
   8 comme en 4 bits, et les experts qui amplifient le bruit.
   Aucune quantification des poids seuls du 12B ne se charge dans SGLang
   0.5.23 : ni le QAT de Google (tailles de poids), ni torchao (option
   retirée), ni bitsandbytes (chargeur de Gemma 4) ; un AWQ communautaire
   (`mattbucci/gemma-4-12B-AWQ`) demande des correctifs du chargeur.
   **Étape J** : Muse Glimmer 30B en INT4 W4A16 sur SGLang est calme (0,009 à
   0,016), tient 274 516 tokens et des lots rapides (140 ms à 2 × 30 000,
   221 ms à 4, en mode `groupe`) : c'est le premier couple qui réunit la
   stabilité, la capacité et le temps réel jusqu'à 4 participants
   (`exps/sglang_lot/README.md`). Sans la tour de vision
   (`--language-model-only`) et avec `--swa-full-tokens-ratio 0.35`, il tient
   aussi 5 participants à 30 000 tokens (349 403 tokens de cache, lots de 268 à
   321 ms, génération comprise).
9. **Décision (Benjamin, 23 novembre)** : défaut accepté pour l'instant. Un
   bruit sans biais ne fausse pas le modèle, mais rend une réponse isolée moins
   pertinente et allonge les expériences, qui doivent répéter leurs mesures.
   La stabilité reste un souhait du cahier des charges, mesuré sans valeur
   cible (`doc/service-llm.md`, § 4) ; tout nouveau candidat passe par cette
   expérience (§ 9).
