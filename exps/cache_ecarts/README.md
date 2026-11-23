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
parlent directement à l'API native de SGLang. Les textes mesurés (`textes/`)
sont trois prompts réels des tests de discipline, copiés ici
(`exps/qualite_jeu/prompts/` n'est pas commité).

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
| A | référence, tel quel | ampleur, signe, localisation, vérification interne |
| B1 | référence, `--kv-cache-dtype bfloat16` | part du cache en fp8 (H3) |
| B2 | référence, `--chunked-prefill-size 8192` | à froid sans morceaux : effet du découpage seul (`compare.py`) |
| B3 | référence, `--attention-backend triton` | autres noyaux d'attention : écart « innocent », et le cache avec ces noyaux |
| B4 | référence, `--enable-deterministic-inference` | le calcul invariant : contrôle |
| B5 | référence, `--disable-radix-cache` | sans cache de préfixe, toutes les variantes doivent coïncider |
| C1 | Qwen3.6-35B-A3B NVFP4 | experts en FP4, sans fenêtre glissante |
| C2 | Gemma 4 12B (ou E4B) en bf16 | architecture Gemma 4 sans quantification ni experts |
| D | vLLM, même checkpoint NVFP4 | SGLang ou le modèle ? (client vLLM à écrire) |
| E | transformers, petit Gemma 4 | la distribution de référence, et le bruit d'une implémentation de référence |

L'ordre et le contenu des étapes C à E dépendront des résultats de A et B.

## Lancer

Serveur lancé, depuis la racine du dépôt (ou par le relais :
`{"script": "cache_ecarts/mesure.py", "args": ["--etiquette", "ref"]}`) :

```
python exps/cache_ecarts/mesure.py --etiquette ref
python exps/cache_ecarts/compare.py resultats/A.json resultats/B.json [--a froid] [--b froid]
```

`mesure.py` vide le cache entre les variantes : pas pendant une partie ni une
autre expérience. Quelques minutes par lancement. Il affiche les réglages du
serveur, un tableau par texte, un tableau des textes réunis, et enregistre
tout dans `resultats/` (non commité) pour `compare.py`.

## Ce qui est mesuré

Pour chaque texte, la même requête : les log-probabilités des 400 derniers
tokens du texte (celle du token effectif et les 20 meilleures, à chaque
position) et la distribution du token qui suivrait (la décision : le texte
est un prompt `<agir>`). Seul change l'état du cache avant la requête :

- `froid`, `froid-bis` : cache vidé (la seconde vérifie la reproductibilité) ;
- `chaud` : aussitôt après, préfixe en cache jusqu'au début de la région ;
- `coupure-k` : cache vidé, puis les k premiers tokens calculés seuls ;
- `morceaux-256`, `morceaux-40` : cache vidé, puis le texte calculé par
  morceaux successifs, comme le contexte d'un participant grandit en partie ;
- `charge-froid`, `charge-chaud` : pendant quatre générations concurrentes.

SGLang ne reprend pas le cache au-delà du début de la région mesurée : toutes
les variantes calculent la région dans la requête elle-même. La colonne
`cache` donne les tokens repris du cache, et ceux qu'on attendait.

Colonnes, par rapport à `froid` : `Δ moyen` (moyenne signée des écarts de
log-probabilité du token effectif, et son erreur type), `|Δ| moy`, `p95`, `max`
(leur ampleur), `VT moy`, `VT max` (variation totale entre les distributions
des 20 meilleurs tokens, par position), `bascules` (positions où le token le
plus probable change), `VT fin` (variation totale sur la décision). Sous le
tableau : l'écart moyen selon la distance à la coupure (0-64, 64-512,
512-1024, au-delà), et la décision à froid face à la variante qui s'en écarte
le plus.

## Résultats

Aucun pour l'instant.
