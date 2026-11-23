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
parlent directement à l'API native de SGLang.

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
| C2 | Gemma 4 12B (ou E4B) en bf16 | architecture Gemma 4 sans quantification ni experts |
| D | vLLM, même checkpoint NVFP4 | SGLang ou le modèle ? (client vLLM à écrire) |
| E | transformers, petit Gemma 4 | la distribution de référence, et le bruit d'une implémentation de référence |

Après A, B1 et C1, ordre conseillé : C2, puis D. B4 (très lent) se fera à la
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

