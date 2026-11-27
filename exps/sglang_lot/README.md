# Expérience : SGLang face aux lots de la phase 4a

But : savoir si SGLang, avec le modèle choisi, tient le rythme exigé par la spec III.2 sur la
machine de Benjamin (RTX 5090, 32 Go). Contexte et attentes envers le service LLM : voir la
discussion de la phase 4a (forme A : gabarit appliqué chez nous, prompt envoyé en tokens ;
interface de type `fork` entre participant et service).

## Lancer le serveur (Docker, Windows)

Qwen3.8-27B est un modèle hybride : 48 couches d'attention linéaire (GDN), dont
l'état récurrent se met en cache par points de sauvegarde, et 16 couches
d'attention classique, dont le cache KV est petit (32,8 Ko par token en fp8).
Les recettes « faible latence » de la documentation de SGLang fixent
`--max-running-requests 1`, ce qui sérialiserait les branches d'un lot : à
proscrire ici. Commande retenue (PowerShell) :

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path nvidia/Qwen3.8-27B-NVFP4 `
    --trust-remote-code `
    --attention-backend flashinfer `
    --kv-cache-dtype fp8_e4m3 `
    --mamba-ssm-dtype bfloat16 `
    --mamba-radix-cache-strategy extra_buffer_lazy `
    --radix-eviction-policy slru `
    --max-running-requests 12 `
    --max-mamba-cache-size 48 `
    --context-length 65536 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.88 `
    --host 0.0.0.0 --port 30000
```

- Budget mémoire (mesuré au premier lancement, 11 novembre 2026) : après les
  poids, il reste environ 10 Go sur la carte ; l'état des couches linéaires et
  le cache KV se partagent ce reste, les graphes CUDA en prennent environ 1 Go.
  Le cache KV coûte 30 Ko par token en fp8 ; il faut environ 105 000 tokens
  pour deux troncs de 50 000 et les branches, soit 3,2 Go.
- `--max-running-requests 12` : n × M = 10 branches (n participants LLM, lots
  de M ticks) plus une génération, plus
  une de marge. Chaque requête en cours réserve 4 emplacements d'état
  (stratégie `extra_buffer_lazy`, sans perte de qualité d'après la doc de
  SGLang, contre 5 pour `extra_buffer`), d'où `--max-mamba-cache-size 48`
  (12 × 4), environ 3,6 Go. Le reste va au cache KV, dont SGLang calcule
  lui-même la taille (ligne `KV Cache is allocated` du journal).
- `--radix-eviction-policy slru` : un état réutilisé au moins deux fois est
  protégé. Le contexte d'un participant est réutilisé par chaque branche ; les
  fins de branche, jamais : elles partent en premier. Avec la politique par
  défaut (`lru`), les fins de branche, plus récentes, faisaient évincer le
  tronc d'un participant, recalculé ensuite en entier (7 s à 50 000 tokens).
- `--mem-fraction-static 0.88` : laisse environ 0,8 Go libre en fonctionnement
  (0,3 Go à 0,9, avec un ralentissement inexpliqué à 50 000 tokens dans une
  série). Le cache KV tient alors 85 809 tokens : deux contextes de 40 000,
  pas deux de 50 000.
- `--mamba-ssm-dtype bfloat16` : un emplacement d'état pèse 74 Mo en bf16 contre
  154 Mo en fp32. La qualité en bf16 est à valider (la doc de SGLang la
  présente comme un compromis à vérifier).
- Premier essai, avec 16 requêtes et 80 emplacements (`extra_buffer`) : l'état
  prenait 5,9 Go et le cache KV n'avait plus que 28 911 tokens, moins qu'un
  seul tronc de 30 000.
- `--attention-backend flashinfer` : requis sur les cartes SM120 (RTX 5090).
- `--kv-cache-dtype fp8_e4m3` : l'export NVIDIA ne déclare pas de format de
  cache, sans ce réglage il serait en bf16 (deux fois plus gros).
- `--chunked-prefill-size 2048` : un tronc froid est calculé par morceaux de
  2 048 tokens, pour que les générations et les lots en cours ne restent pas
  bloqués derrière.
- Pas de décodage spéculatif (MTP) : la vitesse d'écriture n'est pas le goulot,
  et il coûte des emplacements d'état supplémentaires.
- Les analyseurs de raisonnement et d'appels d'outils des recettes ne servent
  qu'aux endpoints de chat ; le banc utilise `/generate`.
- Le volume Docker `hf-cache` garde les poids téléchargés (22 Go environ) entre
  deux lancements et se lit plus vite qu'un dossier Windows monté. Il survit à
  l'arrêt et à la suppression des conteneurs ; seuls `docker volume rm hf-cache`
  ou `docker system prune --volumes` l'effacent.
- `--rm` supprime le conteneur à son arrêt : sans lui, chaque lancement laisse
  un conteneur arrêté (`docker ps -a`, nettoyage par `docker container prune`).

Le premier lancement télécharge le modèle. Pour le télécharger à part, avec la
progression visible et reprise en cas de coupure :

```powershell
docker run --rm -it -v hf-cache:/root/.cache/huggingface lmsysorg/sglang:latest `
  hf download nvidia/Qwen3.8-27B-NVFP4
```

(`huggingface-cli download` si la commande `hf` n'existe pas. Si l'accès est
refusé, accepter la licence sur la page du modèle et passer un jeton de lecture
par `-e HF_TOKEN=<jeton>`, ici et au lancement du serveur.)

Options essayées sans gain : `--language-model-only` (refusée pour
l'architecture de Qwen3.8) ; `--language-only` (acceptée, les requêtes de texte
passent, mais la mémoire des poids et la taille du cache KV restent identiques).

À vérifier dans le journal de démarrage : `max_running_requests` (ne doit pas
être abaissé sous 12), `max_total_num_tokens` (taille du cache KV, viser plus
de 100 000), `max_mamba_cache_size` et `ssm_state size`, et la mémoire libre
restante (`available_gpu_mem`). Ne pas monter `--mem-fraction-static` : la
carte est déjà presque pleine (l'affichage Windows en utilise environ 1,4 Go
si l'écran y est branché).

## Lancer la mesure

```
python exps/sglang_lot/bench.py --url http://localhost:30000
```

Options utiles : `--sizes 2000,10000,30000,50000` (taille des troncs en tokens),
`--participants 2`, `-m 5`, `--reps 10`, `--modes texte,tokens,groupe`. Le script n'utilise
que la bibliothèque standard. Les résultats détaillés sont écrits dans `results/` (non
commité).

Le banc reconnaît seul SGLang ou vLLM (depuis le 24 novembre 2026). vLLM se lance avec
`VLLM_SERVER_DEV_MODE=1` (pour vider le cache entre deux tailles) et
`--enable-prompt-tokens-details` (pour compter les tokens repris du cache). Trois
écarts, décrits en tête du script : la masse des numéros ne compte que ceux qui sont
parmi les meilleurs tokens (`--top`, 20 par défaut, au plus le `--max-logprobs` du
serveur) ; en mode `groupe` (plusieurs prompts par
requête), les tokens repris du cache que vLLM annonce sont faux, et ne sont pas comptés ; mettre un tronc en cache
génère un token.

## Ce qui est mesuré

Pour chaque taille de tronc, avec n participants aux contextes distincts (n,
plutôt que P, qui désigne autre chose dans la spec III.9) :

- **tronc froid** : mise en cache d'un contexte jamais vu ;
- **lot**, selon trois modes d'envoi : `texte` (une requête par branche, en texte, le
  serveur retokenise tout), `tokens` (une requête par branche, en tokens), `groupe` (une
  requête par participant contenant ses M branches) ; on relève la latence du lot entier
  (n × M réponses) et le nombre de tokens réellement calculés (prompt moins cache) ;
- **masse des numéros** : probabilité totale des tokens « 1 », « 2 », « 3 » au premier
  token de réponse ; contrôle grossier que la lecture des probabilités fonctionne (le
  contenu étant synthétique, la valeur elle-même n'a pas de sens) ;
- **lot pendant une génération** : latence d'un lot pendant qu'un participant génère ;
- **génération seule** : délai avant le premier token et débit ;
- **résidence** : les P troncs sont-ils encore en cache à la fin.

Critère principal : un lot est soumis pendant la diffusion du lot précédent et
n'est diffusé qu'une fois réglé ; ses réponses doivent donc arriver avant la fin
de la diffusion du lot précédent, soit en moins de M ticks (0,5 s pour M = 5 et
des ticks de 0,1 s), y compris pendant une génération.

## Résultats (11 novembre 2026)

Qwen3.8-27B NVFP4, commande ci-dessus, 2 participants, M = 5, 10 lots par mode,
mode `tokens` (une requête par branche) et `groupe` (une requête par
participant). Médiane / pire cas.

| Contexte | Lot `tokens` | Lot `groupe` | Lot pendant une génération | Génération seule |
|---|---|---|---|---|
| 30 000 | 287 / 395 ms | 197 / 243 ms | 169 / 364 ms | 1er token 76 ms, 66 tok/s |
| 40 000 | 299 / 389 ms | 214 / 244 ms | 242 / 312 ms | 1er token 72 ms, 63 tok/s |

- Tous les lots restent sous le budget de 0,5 s, y compris pendant une
  génération. La latence d'un lot dépend peu de la taille du contexte : seuls
  les 400 à 600 tokens nouveaux du lot sont calculés.
- Le contexte courant de chaque participant reste en cache jusqu'au bout ; seul
  l'état du tronc nu est évincé, sans conséquence puisque la suite s'appuie sur
  des points de sauvegarde plus profonds.
- Une série antérieure, à 0,9 et sans `slru`, a montré que le mode `texte` (le
  serveur retokenise tout le contexte) se dégrade avec la taille : 178 ms à
  2 000 tokens, 543 ms à 50 000. Envoyer des tokens est nécessaire.
- Tronc froid : environ 7 000 tokens/s (5 s pour 40 000 tokens), coût d'un
  démarrage ou d'une reconstruction de contexte.
- L'état des couches linéaires est sauvegardé tous les 64 tokens : chaque
  branche recalcule jusqu'à 63 tokens en plus de sa propre fin.
- Les mesures varient sensiblement d'une série à l'autre sur cette machine
  (jusqu'à un facteur 1,5 sur les médianes) : comparer des réglages sur
  plusieurs séries.

### Cinq participants (contextes de 12 000 tokens, même commande)

Deux séries :

| | Série 1 | Série 2 |
|---|---|---|
| Lot `tokens` (25 requêtes) | 448 / 566 ms | 375 / 436 ms |
| Lot `groupe` | 383 / 427 ms | 331 / 387 ms |
| Lot pendant une génération | 417 / 461 ms | 373 / 2 411 ms, un contexte recalculé |
| Lot pendant une reconstruction (contexte froid de 8 000 tokens) | — | 812 ms (un seul lot) |
| Génération seule, premier token | 100 ms | 1 172 ms (contexte de Zorro recalculé) |

- Le coût d'un lot croît avec le nombre de requêtes (environ 15 ms par
  requête), peu avec le nombre de tokens calculés ou la taille du contexte.
- Avec 25 requêtes par lot, les 12 places de requêtes simultanées sont
  toujours occupées ; elles réservent 12 × 4 = 48 emplacements d'état, toute
  la réserve. Il ne reste rien pour garder les points de sauvegarde des
  contextes : d'où les contextes évincés puis recalculés de la série 2. Avec
  deux participants (11 requêtes, 44 emplacements), ça passait.
- Pistes pour ce cas (sans humain, donc sans contrainte de temps réel) : moins
  de requêtes simultanées, pour libérer des emplacements au profit du cache ;
  cache hiérarchique vers la RAM (`--enable-hierarchical-cache`) ; 3
  emplacements par requête (`SGLANG_OPT_MAMBA_SKIP_DECODE_LOCK=1`). Non testé.

## Gemma 4 26B A4B (11 novembre 2026)

MoE (4 milliards de paramètres actifs), attention à fenêtre glissante (1 024
tokens) sur 5 couches sur 6 : pas d'état récurrent, cache de préfixe au token
près. Export NVIDIA en NVFP4 (experts seulement).

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path nvidia/Gemma-4-26B-A4B-NVFP4 `
    --trust-remote-code `
    --moe-runner-backend flashinfer_cutlass `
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

- Poids : 18,8 Go. SGLang choisit seul le backend d'attention (`triton` ; sa
  liste pour Gemma 4 exclut `flashinfer`) et désactive les graphes CUDA de
  calcul des prompts pour ce modèle multimodal.
- `--swa-full-tokens-ratio 0.15` : la réserve des couches à fenêtre glissante
  coûte environ 100 Ko par token, celle des couches complètes environ 9,5 Ko.
  Par défaut (0,8), la première prenait 6,7 Go pour 70 736 tokens et la seconde
  ne tenait que 88 420 tokens. Or un contexte n'a besoin de la fenêtre que pour
  ses 1 024 derniers tokens. À 0,15 : 318 314 tokens pour les couches complètes,
  47 747 pour la fenêtre — de quoi garder 5 × 30 000 + 20 000 tokens avec une
  large marge.
- 32 requêtes simultanées : sans état récurrent, rien ne s'y oppose ; les 25
  branches d'un lot à cinq passent en une vague.
- Priorités (conception 7.2) : la plus petite valeur passe d'abord, et la
  priorité ne fait que choisir quelle requête admettre, sans jamais
  préempter (vérifié : `exps/sglang_priorite/`). Les mesures ci-dessous ont
  été faites sans ces options.
- Le cache en fp8 n'a pas de facteurs d'échelle dans l'export (1,0 par défaut) :
  à surveiller dans la qualité des réponses.

Résultats, 5 participants, M = 5 (médiane / pire cas) :

| Contexte | Lot `tokens` | Lot `groupe` | Pendant une génération | Pendant une reconstruction | Génération seule |
|---|---|---|---|---|---|
| 12 000 | 134 / 2 100 ms ¹ | 149 / 190 ms | 136 / 211 ms | 303 ms (8 000 tokens en 0,5 s) | 41 ms puis 129 tok/s |
| 30 000 ² | 223 / 238 ms | 209 / 267 ms | 207 / 245 ms | 911 ms (20 000 tokens en 1,1 s) | 75 ms puis 125 tok/s |

¹ Pic isolé, probablement une compilation de noyau Triton au premier usage
(le journal en signale une après le démarrage). ² Avec
`--swa-full-tokens-ratio 0.15` ; la mesure à 12 000 était au réglage par défaut.

- Aucun contexte recalculé ; tous les contextes courants, et même les troncs
  nus, restent en cache jusqu'au bout (au token près).
- Comparé à Qwen3.8-27B à cinq participants : lots environ deux fois plus
  rapides, génération deux fois plus rapide, tronc froid à environ 16 000
  tokens/s (contre 7 000), et plus de trois fois plus de cache.
- Pendant une reconstruction, un lot dépasse le budget du temps réel (911 ms à
  30 000 tokens) : sans conséquence sans humain ; avec des humains, réduire
  `--chunked-prefill-size` étalerait la reconstruction pour moins gêner les lots
  (à mesurer).
- La masse des numéros d'action atteint 0,95 à 0,99 (0,65 à 0,83 avec
  Qwen3.8) : sur ce contenu synthétique, le modèle respecte mieux le format
  attendu. Indice seulement, pas une mesure de qualité.

## Qwen3.6-35B-A3B (11 novembre 2026)

MoE (3 milliards de paramètres actifs) hybride, comme Qwen3.8 : 30 couches
d'attention linéaire et 10 d'attention classique. Export NVIDIA en NVFP4.

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path nvidia/Qwen3.6-35B-A3B-NVFP4 `
    --trust-remote-code `
    --attention-backend flashinfer `
    --moe-runner-backend flashinfer_cutlass `
    --kv-cache-dtype fp8_e4m3 `
    --mamba-ssm-dtype bfloat16 `
    --mamba-radix-cache-strategy extra_buffer_lazy `
    --radix-eviction-policy slru `
    --max-running-requests 16 `
    --max-mamba-cache-size 80 `
    --context-length 65536 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.88 `
    --host 0.0.0.0 --port 30000
```

- Poids : 20,7 Go. Emplacement d'état : environ 31 Mo en bf16 (80 pour 2,5 Go).
  Cache KV : 333 768 tokens, environ 9,8 Ko par token. Il reste 1,8 Go libre.
- 16 requêtes simultanées × 4 emplacements réservent 64 des 80 emplacements :
  il n'en reste que 16 pour les points de sauvegarde des contextes, ce qui ne
  suffit pas toujours (voir ci-dessous). À 31 Mo l'emplacement, en ajouter est
  peu coûteux (non testé).

Résultats, 5 participants, M = 5 (médiane / pire cas) :

| Contexte | Lot `tokens` | Lot `groupe` | Pendant une génération | Pendant une reconstruction | Génération seule ¹ |
|---|---|---|---|---|---|
| 12 000 | 243 / 397 ms | 197 / 254 ms | 197 / 334 ms | 266 ms (8 000 tokens en 0,5 s) | 581 ms puis 97 tok/s |
| 30 000 | 304 / 470 ms | 248 / 317 ms | 262 / 2 925 ms, un tronc recalculé | 1 281 ms (20 000 tokens en 1,5 s) | 1 735 ms puis 109 tok/s |

¹ Le premier token tardif vient d'un défaut du banc à ce moment-là : la
génération repartait du tronc nu, dont l'état avait été évincé, donc recalculé
en entier. Corrigé depuis : la génération prolonge le contexte courant.

- Entre Qwen3.8-27B et Gemma 4 26B A4B sur les lots ; génération rapide.
- La réserve d'états reste le point faible : un contexte recalculé pendant les
  lots à 30 000 tokens, et des points de sauvegarde évincés.
- Masse des numéros d'action : 0,72 à 0,81, comme Qwen3.8.

## Gemma 4 12B en bf16 (24 novembre 2026)

Dense, sans quantification, même architecture d'attention que le 26B A4B
(fenêtre glissante de 1 024 tokens sur 5 couches sur 6). Candidat pour la
stabilité des probabilités (`exps/cache_ecarts/`, étapes C2 et H). Commande
du 26B A4B ci-dessus, avec `--model-path google/gemma-4-12B-it`, sans
`--moe-runner-backend`, et `--swa-full-tokens-ratio 0.06` (job 227).

- Poids : 23,75 Go ; il ne reste que 2,62 Go de cache : 156 113 tokens dans
  les couches complètes, 9 366 dans la fenêtre (à 0,15 : 86 172 et 12 925).
  Coût : environ 8 Kio par token complet et 160 Kio par token de fenêtre, en
  fp8.

Résultats, 5 participants, M = 5, contextes de 12 000 tokens (médiane / pire
cas) :

| Lot `tokens` | Lot `groupe` | Pendant une génération | Pendant une reconstruction | Génération seule |
|---|---|---|---|---|
| 15 843 / 27 952 ms | 10 281 / 10 931 ms | 8 551 / 8 765 ms (génération : 2 tok/s) | 11 297 ms | 60 ms puis 57 tok/s |

- **Inutilisable à cinq** : chaque lot recalcule les troncs (10 recalculs
  par mode, 72 000 à 114 000 tokens calculés par lot au lieu de quelques
  centaines) ; à la fin, un seul contexte courant sur cinq reste en cache. La
  réserve de la fenêtre est trop petite. Hypothèse : chaque préfixe réutilisable
  garde ses 1 024 derniers tokens de fenêtre, et chaque participant en a deux
  (le tronc nu et le contexte courant), soit environ 10 000 tokens pour cinq,
  plus les branches en cours ; le 26B A4B en avait 47 747.
- À 30 000 tokens, troncs froids en 4,8 s (environ 6 200 tokens/s, contre
  16 000 pour le 26B A4B) ; les lots n'ont pas été mesurés (serveur arrêté).
- La génération seule plafonne à 57 tok/s : un modèle dense lit tous ses
  poids (24 Go) à chaque token.
- Masse des numéros d'action : 0,41 à 0,75.

## Gemma 4 12B QAT W4A16, sur vLLM (24 novembre 2026)

`google/gemma-4-12B-it-qat-w4a16-ct` (poids en 4 bits, activations en 16 bits,
dense), vLLM 0.34.0, cache en bf16 ; candidat calme et de capacité suffisante
(`exps/cache_ecarts/`, étape G). Jobs 228 à 231 :

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  -e VLLM_SERVER_DEV_MODE=1 `
  vllm/vllm-openai:latest `
    --model google/gemma-4-12B-it-qat-w4a16-ct `
    --port 30000 `
    --max-model-len 32768 `
    --gpu-memory-utilization 0.88 `
    --max-num-seqs 32 `
    --max-logprobs 100 `
    --enable-prompt-tokens-details
```

Résultats, M = 5, mode `tokens` (médiane / pire cas ; `groupe` est un peu plus
lent ici, de 10 à 20 %) :

| Participants × contexte | Lot | Pendant une génération ¹ | Pendant une reconstruction | Génération seule |
|---|---|---|---|---|
| 5 × 12 000 | 387 / 529 ms | 543 / 594 ms (52 tok/s) | 1 311 ms (8 000 tokens en 1,5 s) | 51 ms puis 132 tok/s |
| 2 × 30 000 | 436 / 463 ms | 538 / 612 ms (50 tok/s) | 3 262 ms (20 000 tokens en 3,5 s) | 92 ms puis 123 tok/s |
| 4 × 30 000 | 760 / 792 ms | 972 / 1 044 ms (41 tok/s) | 3 588 ms | 89 ms puis 123 tok/s |
| 5 × 30 000 | 951 / 1 005 ms | 1 206 / 1 217 ms (35 tok/s) | 3 826 ms (20 000 tokens en 4,1 s) | 94 ms puis 119 tok/s |

¹ Lots en mode `groupe`.

- Journal de démarrage : backend d'attention `TRITON_ATTN`, imposé par vLLM
  (« têtes de tailles différentes, 256 et 512 : FA4 indisponible ») ;
  `max_num_batched_tokens` à 2 496 (préremplissage par morceaux) ; tranches de
  cache de 256 tokens (« kv lcm block sizes 256 ») ; 249 536 tokens de cache en
  bf16 (17,9 Gio). vLLM prend aussi, par défaut, `temperature`, `top_k` et
  `top_p` du `generation_config.json` du modèle (1,0, 64, 0,95), à défaut de
  `--generation-config vllm`.
- Aucun contexte recalculé : à la fin, tous les contextes courants et les
  troncs nus sont en cache. vLLM ne reprend le cache que par tranches de 256
  tokens (contexte de 30 155 tokens, 29 952 repris) : chaque branche recalcule
  jusqu'à 256 tokens du tronc, d'où 1 454 tokens calculés par lot à 12 000 et
  3 142 à 30 000.
- **Le temps réel ne tient pas à 30 000 tokens** : le budget (0,5 s pour M = 5)
  n'est tenu que de justesse à 2 participants, sans génération en cours ; à 4,
  un lot prend 760 ms. Le lot coûte environ 190 ms par participant à 30 000
  tokens et 75 ms à 12 000 : le temps grandit avec la longueur du contexte.
- Tronc froid : environ 6 300 tokens/s (12 000 tokens en 1,6 s, 30 000 en
  4,8 s), comme le 12B en bf16 sur SGLang : un modèle dense de 12 milliards de
  paramètres calcule chaque token trois fois plus que le 26B A4B (4 milliards
  actifs).
- Génération seule : 119 à 132 tok/s, comme le 26B A4B (poids de 8 Go
  seulement) ; mais elle tombe à 35 à 54 tok/s pendant les lots.
- `--top 100` (job 229) ne coûte rien de mesurable par rapport à `--top 20`
  (job 228).
- `--max-num-batched-tokens 8192` et `--generation-config vllm` (jobs 232 à
  234), pour qu'un lot tienne en une passe : rien ne change (432 ms à 2 × 30 000,
  770 ms à 4, 1 021 ms à 5). La limite est le calcul de l'attention sur le
  contexte, refait pour chaque branche par le noyau `TRITON_ATTN` de vLLM :
  environ 40 ms par branche à 30 000 tokens, contre environ 8 ms pour le 26B A4B
  sur SGLang, triton aussi. Estimation : un tronc froid de 30 000 tokens et un lot
  de 2 × 30 000 demandent le même temps par paire (requête, clé) des couches
  globales.
- Masse des numéros : 0,58 à 0,91.

## Gemma 4 12B en FP8 (24 novembre 2026)

Le checkpoint bf16 quantifié en FP8 par SGLang au chargement
(`--quantization fp8`), cache en bf16 ; commande du 26B A4B avec
`--model-path google/gemma-4-12B-it`, `--quantization fp8` et sans
`--moe-runner-backend` ni `--kv-cache-dtype` (jobs 237 à 239). Poids : 13,7 Go ;
207 765 tokens dans les couches complètes, 31 164 dans la fenêtre.

Résultats, M = 5 (médiane / pire cas) :

| Participants × contexte | Lot `tokens` | Lot `groupe` | Pendant une génération | Pendant une reconstruction | Génération seule |
|---|---|---|---|---|---|
| 5 × 12 000 | 224 / 275 ms | 197 / 208 ms | 223 / 287 ms (30 tok/s) | 651 ms | 75 ms puis 40 tok/s |
| 2 × 30 000 | 216 / 294 ms | 218 / 263 ms | 250 / 261 ms (29 tok/s) | 2 316 ms | 128 ms puis 35 tok/s |
| 4 × 30 000 | 377 / 17 860 ms ¹ | 313 / 332 ms | 350 / 14 697 ms ¹ (5 tok/s) | 2 368 ms | 129 ms puis 36 tok/s |
| 5 × 30 000 | 3 820 / 45 313 ms ¹ | 374 / 425 ms | 15 431 / 20 755 ms ¹ (1 tok/s) | 12 625 ms | 4 494 ms ¹ puis 37 tok/s |

¹ Contextes évincés puis recalculés.

- Les lots eux-mêmes sont rapides, deux à trois fois plus que sur vLLM : le
  noyau d'attention de SGLang n'a pas la lenteur de celui de vLLM.
- Mais à partir de 4 × 30 000 tokens, des contextes sont évincés (mode
  `tokens`, et pendant une génération) ; la réserve de la fenêtre (31 164
  tokens) ne suffit plus à 25 requêtes séparées, alors que celle du 26B A4B
  (47 747) suffisait.
- Génération lente (35 à 40 tok/s, contre 125 pour le 26B A4B), et troncs
  froids lents (30 000 tokens en 4,2 à 4,8 s) : le calcul en FP8 n'est pas
  rapide sur cette carte, du moins par ce chemin.
- Bruit : presque celui du NVFP4 (`exps/cache_ecarts/`, étape I). Écarté.

## Muse Glimmer 30B INT4 (24 novembre 2026)

`RedHatAI/Muse-Glimmer-30B-INT4` (dense, poids en INT4 W4A16, activations en
16 bits ; trois couches à fenêtre glissante de 2 048 tokens pour une globale,
2 têtes de clés et valeurs), cache en bf16 ; commande dans
`exps/cache_ecarts/README.md`, étape J (jobs 243 à 245). Poids : 21,4 Go, dont
la tour de vision ; 274 516 tokens dans les couches complètes (environ 13 Kio
par token), 41 177 dans la fenêtre (environ 39 Kio par token) ; attention
`flashinfer`, choisie par SGLang.

Résultats, M = 5 (médiane / pire cas) :

| Participants × contexte | Lot `tokens` | Lot `groupe` | Pendant une génération ¹ | Pendant une reconstruction | Génération seule |
|---|---|---|---|---|---|
| 5 × 12 000 | 209 / 219 ms | 216 / 237 ms | 213 / 247 ms (47 tok/s) | 1 988 ms | 29 ms puis 72 tok/s |
| 2 × 30 000 | 140 / 145 ms | 143 / 150 ms | 154 / 164 ms (54 tok/s) | 5 174 ms | 31 ms puis 73 tok/s |
| 4 × 30 000 | 225 / 52 366 ms ² | 221 / 250 ms | 239 / 246 ms (47 tok/s) | 5 271 ms | 30 ms puis 71 tok/s |
| 5 × 30 000 | 72 511 / 109 310 ms ² | 268 / 295 ms | 27 289 / 36 641 ms ² (1 tok/s) | 50 286 ms ² | 8 334 ms ² puis 72 tok/s |
| 5 × 30 000, ratio 0,35 ³ | — | 281 / 27 118 ms ² | 272 / 323 ms (45 tok/s) | 5 310 ms | 45 ms puis 72 tok/s |
| **5 × 30 000, ratio 0,35, sans la vision ⁴** | **268 / 285 ms** | **274 / 293 ms** | **281 / 321 ms (44 tok/s)** | 5 418 ms | 41 ms puis 71 tok/s |

¹ Lots en mode `groupe`. ² Contextes évincés puis recalculés. ³ Job 247,
`--swa-full-tokens-ratio 0.35` : 194 170 tokens globaux, 67 959 de fenêtre ;
4 lots sur 10 ont encore recalculé un tronc. ⁴ Job 249, avec en plus
`--language-model-only` (la tour de vision n'est pas chargée) : poids 17,6 Go,
cache 8,9 Go, 349 403 tokens globaux et 122 291 de fenêtre ; aucun recalcul,
tous les contextes en cache à la fin.

- **Le temps réel tient jusqu'à 4 participants à 30 000 tokens** en mode
  `groupe` (celui de l'adaptateur de jidar) : lots de 140 à 239 ms, génération
  comprise, pour un budget de 0,5 s ; et à 5 × 12 000.
- **À 5 × 30 000, il faut agrandir la réserve de la fenêtre** : au réglage
  d'origine (0,15), des contextes sont évincés pendant une génération, et le
  mode `tokens` (25 requêtes séparées) déborde dès 4 participants. La fenêtre
  fait 2 048 tokens, et chaque branche en cours garde la sienne : 25 branches
  en demandent environ 51 000. À 0,35, il en reste peu de marge ; sans la tour
  de vision (`--language-model-only`), les deux réserves sont larges et **les
  5 participants à 30 000 tokens tiennent le temps réel** (lots de 268 à
  321 ms, génération comprise).
- Tronc froid lent : environ 3 000 à 3 600 tokens/s (30 000 tokens en 8 à
  10 s) ; un lot pendant une reconstruction attend la fin de celle-ci (5 s
  pour 20 000 tokens), sans priorités (le banc n'en donne pas) : à mesurer avec
  les priorités de la conception 7.2.
- Génération : 71 à 73 tok/s seule, 47 à 54 pendant les lots.
- Masse des numéros : 0,93 à 0,94.
- Le modèle raisonne par défaut avant de répondre ; le contenu du banc, qui ne
  passe pas par le modèle de conversation, n'en est pas affecté.

## Qwen3.8-27B W4A16 (27 novembre 2026)

`RedHatAI/Qwen3.8-27B-INT4`, cache en fp8, commande de `doc/serveurs.md`
(« Qwen3.8-27B W4A16 ») : 168 049 tokens de cache (86 000 pour l'export
NVFP4, aux poids plus lourds). Travaux 373 et 374, M = 5, médiane / pire cas :

| | 2 × 30 000 | 2 × 40 000 | 4 × 30 000 |
|---|---|---|---|
| Lot `groupe` | 324 / 413 ms | 302 / 359 ms | 643 / 1 197 ms |
| Lot `tokens` | 450 / 1 123 ms | 357 / 425 ms | 797 / 1 153 ms |
| Lot pendant une génération | 406 / 473 ms | 343 / 445 ms | 988 / 12 553 ms, un tronc recalculé |
| Génération | 26 à 41 tok/s | 26 à 30 tok/s | 8 tok/s pendant les lots, 70 seule |
| Tronc froid | 2 600 à 3 500 tok/s | 2 500 à 3 400 tok/s | 2 900 à 3 500 tok/s |

- **Deux participants LLM tiennent le temps réel** (lots sous 0,5 s, même
  pendant une génération), quatre non.
- Plus lent que l'export NVFP4 (lots de 197 à 214 ms à 2 participants, tronc
  froid à 7 000 tok/s) : noyaux Marlin pour les poids en 4 bits.
- Une reconstruction de contexte bloque les lots une dizaine de secondes.

## Comparaison à cinq participants (lot `groupe`, médiane)

| | Qwen3.8-27B | Qwen3.6-35B-A3B | Gemma 4 26B A4B | Gemma 4 12B bf16 | Gemma 4 12B QAT (vLLM) | Muse Glimmer 30B INT4 |
|---|---|---|---|---|---|---|
| Cache disponible | 86 000 tokens | 334 000 | 318 000 | 156 000 (fenêtre : 9 400) | 249 536 | 349 403 (fenêtre : 122 291) ¹ |
| Lot à 12 000 tokens | 331 à 383 ms | 197 ms | 149 ms | 10 281 ms | 471 ms | 216 ms |
| Lot à 30 000 tokens | ne tient pas | 248 ms | 209 ms | non mesuré | 1 074 ms | 274 ms ¹ |
| Contextes recalculés | oui | oui, à 30 000 | aucun | à chaque lot | aucun | aucun ¹ |
| Génération seule | 68 tok/s | 97 à 109 tok/s | 125 à 129 tok/s | 57 tok/s | 119 à 132 tok/s | 71 à 73 tok/s |
| Masse des numéros | 0,65 à 0,83 | 0,72 à 0,81 | 0,95 à 0,99 | 0,41 à 0,75 | 0,70 à 0,89 | 0,93 à 0,94 |

¹ Muse Glimmer avec `--swa-full-tokens-ratio 0.35 --language-model-only`.
