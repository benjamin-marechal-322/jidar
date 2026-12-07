# Serveurs d'inférence : lancer, vérifier, utiliser

Aide-mémoire pour faire tourner les LLM sur la machine de Benjamin (Windows,
PowerShell, Docker Desktop, une carte graphique). Le pourquoi des réglages et
les mesures sont ailleurs : `doc/service-llm.md` (attentes et choix),
`exps/sglang_lot/README.md` (performance), `exps/qualite_jeu/README.md`
(qualité).

## En bref

1. Lancer le serveur Gemma (commande ci-dessous) dans un terminal ; il est prêt
   quand le journal affiche `The server is fired up and ready to roll!`.
2. Au besoin, lancer le relais dans un autre terminal, depuis la racine du
   dépôt : `python exps/relai.py` (pour que Claude enchaîne les expériences).
3. Arrêter : Ctrl+C dans le terminal du serveur (et du relais). Le conteneur
   est supprimé à l'arrêt (`--rm`) ; le modèle téléchargé reste.

Un seul serveur à la fois : ils écoutent tous sur le port 30000 et occupent
toute la carte. L'optimiseur sait lancer lui-même ceux de Gemma et de
Qwen3.8-27B W4A16, et passer de l'un à l'autre (clé `serveurs` d'`optimiser.py`) :
leurs commandes sont reprises dans `exps/optimisation/serveurs.toml`, à
tenir à jour avec celles d'ici. Ninfer (Qwen en local, pour un agent de code local) occupe
aussi la carte quand il tourne : le couper avant de lancer un de ces
serveurs.

## Le serveur de référence : Gemma 4 26B A4B

Choix provisoire de la phase 4a (`doc/service-llm.md`, § 8), celui que décrit
la fiche `data/modeles/gemma-4-26b-a4b.toml`.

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
    --mem-fraction-static 0.84 `
    --host 0.0.0.0 --port 30000
```

`--mem-fraction-static 0.84` (0,88 jusqu'au 30 novembre 2026) : à 0,88, une
autre application qui occupe un peu plus de mémoire de la carte suffit à
faire déborder SGLang dans la mémoire partagée de Windows, sans aucune erreur,
mais six fois plus lentement (essai5 de l'optimisation : 1 Go en mémoire
partagée, précalcul à 537 tokens/s contre 3 090). Il reste environ 250 000
tokens de cache, plusieurs fois ce qu'utilise une partie. Le réglage
« CUDA – Sysmem Fallback Policy » du panneau NVIDIA est mis à « Prefer No
Sysmem Fallback » : un débordement devient une erreur au lieu d'une lenteur.

Les trois options de priorité sont nécessaires au participant LLM : les
requêtes les plus urgentes passent d'abord, sans interrompre celles qui
tournent (conception 7.2).

## Essai : Mistral Small 3.1 24B, cache en NVFP4

Dense, attention ordinaire (40 couches, 8 têtes de clés et valeurs, pas de
fenêtre glissante) : environ 160 Kio de cache par token en bf16, 45 Kio en
NVFP4. Poids du texte en 4 bits, activations en 16 bits (W4A16 de Red Hat,
compressed-tensors ; tour de vision, projecteur et couche de sortie en bf16).
Le cache en NVFP4 demande le correctif de SGLang 0.5.23 de `exps/cache_ecarts/`
(étape N) ; commande à lancer depuis la racine du dépôt. Fiche
`data/modeles/mistral-small-3.1-24b.toml`.

La 3.2 n'a pas de version W4A16 officielle ; la version communautaire
`gratex/mistral-small-3.2-24b-Instruct-GPTQ-W4A16` ne se charge pas dans
SGLang 0.5.23 (tokeniseur défectueux, puis noms de poids du projecteur au
format de Mistral : `multi_modal_projector.w_in`), 27 novembre 2026.

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 -e HF_TOKEN `
  -v hf-cache:/root/.cache/huggingface `
  -v sglang-cache:/root/.cache/sglang `
  -v "${PWD}\exps\cache_ecarts:/exp" `
  --entrypoint bash lmsysorg/sglang:latest `
  -c 'python3 /exp/correctif_fp4.py && exec sglang serve --model-path RedHatAI/Mistral-Small-3.1-24B-Instruct-2503-quantized.w4a16 --kv-cache-dtype nvfp4 --radix-eviction-policy slru --enable-priority-scheduling --disable-priority-preemption --schedule-low-priority-values-first --max-running-requests 32 --context-length 65536 --chunked-prefill-size 2048 --mem-fraction-static 0.88 --host 0.0.0.0 --port 30000'
```

## Écarté : gpt-oss-20b

Écarté le 27 novembre 2026 pour sa qualité de jeu (`exps/qualite_jeu/README.md`) ;
bruit calme (`exps/cache_ecarts/`, étape M).

OpenAI : 21 milliards de paramètres, 3,6 actifs ; experts en MXFP4, le reste
en bf16 ; 24 couches, une sur deux à fenêtre glissante de 128 tokens.
Accès libre (Apache 2.0), pas de jeton. Fiche `data/modeles/gpt-oss-20b.toml`.

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  -v sglang-cache:/root/.cache/sglang `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path openai/gpt-oss-20b `
    --attention-backend triton `
    --moe-runner-backend marlin `
    --kv-cache-dtype bfloat16 `
    --radix-eviction-policy slru `
    --enable-priority-scheduling `
    --disable-priority-preemption `
    --schedule-low-priority-values-first `
    --max-running-requests 32 `
    --context-length 65536 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.80 `
    --host 0.0.0.0 --port 30000
```

- `--moe-runner-backend marlin` : experts calculés avec des activations en
  bf16. Par défaut sur les cartes SM120, SGLang 0.5.23 prend le noyau CUTLASS
  de FlashInfer, qui quantifie les activations en MXFP8 : une source de bruit
  de plus. L'autre noyau en bf16, `triton_kernel`, ne tourne pas sur ces
  cartes : SGLang lui interdit le mode persistant, que la bibliothèque
  `triton_kernels` de l'image exige pour ces poids (arrêt au démarrage, même
  sans graphes CUDA du pré-remplissage ; 27 novembre 2026).
- `--attention-backend triton` : celui que SGLang choisit pour ce modèle sur
  les cartes SM120 (les « sinks » d'attention de gpt-oss).
- `--kv-cache-dtype bfloat16` : le cache est petit (couches à fenêtre
  glissante) ; la pleine précision écarte une source de bruit.

## Écarté : Nemotron 3.5 Lightning 30B-A3B

Écarté le 27 novembre 2026 : SGLang 0.5.23 calcule faux quand il reprend un
état Mamba du cache ou groupe des requêtes (`exps/cache_ecarts/`, étape L), et
le modèle joue mal (`exps/qualite_jeu/README.md`).
Avec `--mamba-radix-cache-strategy no_buffer`, il faut aussi
`--disable-overlap-schedule` ; ça ne corrige rien.

Pour juger sa qualité sans ce défaut (ni cache de préfixes, ni lots :
chaque calcul part de zéro, une requête à la fois ; trop lent pour jouer en
temps réel, assez pour `exps/qualite_jeu/discipline.py`) :

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  -v sglang-cache:/root/.cache/sglang `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4 `
    --trust-remote-code `
    --attention-backend flashinfer `
    --kv-cache-dtype bfloat16 `
    --mamba-ssm-dtype float32 `
    --disable-radix-cache `
    --disable-overlap-schedule `
    --enable-priority-scheduling `
    --disable-priority-preemption `
    --schedule-low-priority-values-first `
    --max-running-requests 1 `
    --max-mamba-cache-size 8 `
    --cuda-graph-max-bs-decode 1 `
    --context-length 65536 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.80 `
    --host 0.0.0.0 --port 30000
```

La commande du premier essai, pour mémoire :

Hybride (NVIDIA, août 2026) : 52 couches, couches à état récurrent (Mamba-2)
et couches d'experts entrelacées, quelques couches d'attention seulement
(2 têtes de clé-valeur) ; environ 6 Kio de cache par token en bf16. Export
officiel NVFP4 : experts en 4 bits sur les poids seuls (activations en
16 bits), projections des couches Mamba en fp8 (poids et activations), cache
déclaré en fp8. Accès libre (licence OpenMDW), pas de jeton. Fiche
`data/modeles/nemotron-3.5-lightning.toml`.

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  -v sglang-cache:/root/.cache/sglang `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4 `
    --trust-remote-code `
    --attention-backend flashinfer `
    --kv-cache-dtype bfloat16 `
    --mamba-ssm-dtype float32 `
    --mamba-radix-cache-strategy extra_buffer_lazy `
    --radix-eviction-policy slru `
    --enable-priority-scheduling `
    --disable-priority-preemption `
    --schedule-low-priority-values-first `
    --max-running-requests 12 `
    --max-mamba-cache-size 48 `
    --cuda-graph-max-bs-decode 12 `
    --context-length 65536 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.80 `
    --host 0.0.0.0 --port 30000
```

- `-v sglang-cache:/root/.cache/sglang` : garde les noyaux compilés et les
  réglages de FlashInfer. Au premier lancement, SGLang compile le noyau des
  experts en 4 bits (`moe_wna16_marlin`) pour la carte : une quinzaine de
  minutes après les lignes `[AutoTuner]`, sans rien afficher et à peu de
  processeur (25 novembre 2026). Sans ce volume, c'est à refaire à chaque
  lancement.
- `--mem-fraction-static 0.80`, 12 requêtes, 48 emplacements d'état : le
  chargement des poids déborde un moment de la carte (mémoire partagée de
  Windows) ; à 0,88 et 80 emplacements, la mémoire partagée restait occupée.
  Il reste 263 164 tokens de cache.
- `--kv-cache-dtype bfloat16` : le cache est si petit que le fp8 déclaré par
  l'export ne gagnerait rien d'utile ; la pleine précision écarte une source
  de bruit.
- `--mamba-ssm-dtype float32` : l'état récurrent en pleine précision (environ
  48 Mo par emplacement, 4 Go pour 80) ; la recette de NVIDIA pour SGLang
  prend `float16`, plus léger.
- `--attention-backend flashinfer` : requis sur les cartes SM120 pour Qwen
  (`exps/sglang_lot/`), repris par prudence.
- Ni décodage spéculatif (MTP, DFlash), ni analyseur de raisonnement : le
  participant passe par `/generate`.

## Écarté : Ministral 3 14B Instruct

Dense, sans fenêtre glissante (environ 160 Kio de cache par token en bf16) ;
modèle en accès restreint : accepter sa licence sur Hugging Face et passer un
jeton (`$env:HF_TOKEN = "hf_…"` dans la fenêtre PowerShell). SGLang 0.5.23
refuse `--language-model-only` pour ce modèle, et le charge sans quantification
(26,6 Go de poids, 73 723 tokens de cache, 25 novembre 2026) ; fiche
`data/modeles/ministral-3-14b.toml`.

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 -e HF_TOKEN `
  -v hf-cache:/root/.cache/huggingface lmsysorg/sglang:latest `
  sglang serve --model-path mistralai/Ministral-3-14B-Instruct-2512 `
  --radix-eviction-policy slru `
  --enable-priority-scheduling --disable-priority-preemption `
  --schedule-low-priority-values-first --max-running-requests 32 `
  --context-length 65536 --chunked-prefill-size 2048 `
  --mem-fraction-static 0.88 --host 0.0.0.0 --port 30000
```

## Écarté : Muse Glimmer 30B INT4

Dense, poids en INT4 (W4A16), cache en bf16 : calme, 349 403 tokens de cache,
5 participants à 30 000 tokens en temps réel (`exps/cache_ecarts/`, étape J ;
`exps/sglang_lot/`, 24 novembre 2026). Écarté le 25 novembre pour sa qualité
de jeu (`doc/service-llm.md`, § 7) ; la commande reste pour rejouer les
expériences (fiche `data/modeles/muse-glimmer-30b.toml`).

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path RedHatAI/Muse-Glimmer-30B-INT4 `
    --trust-remote-code `
    --language-model-only `
    --swa-full-tokens-ratio 0.35 `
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

- `--language-model-only` : la tour de vision n'est pas chargée (4 Go de plus
  pour le cache) ; les requêtes avec images sont refusées.
- `--swa-full-tokens-ratio 0.35` : la fenêtre glissante fait 2 048 tokens, et
  chaque branche en cours garde la sienne ; au réglage de Gemma (0,15), elle
  déborde à 5 participants.

## Les autres modèles étudiés

Écartés pour l'instant, gardés pour les comparaisons. Les commandes portent
les mêmes options de priorité que Gemma : la démo des participants LLM y
tourne telle quelle, et elles ne changent rien aux expériences.

### Qwen3.8-27B, précision réduite

État récurrent en bf16, cache en fp8 : la configuration rapide, mesurée dans
`exps/sglang_lot/`. Fiche `data/modeles/qwen3.8-27b.toml` (27 novembre 2026).

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  -v sglang-cache:/root/.cache/sglang `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path nvidia/Qwen3.8-27B-NVFP4 `
    --trust-remote-code `
    --attention-backend flashinfer `
    --kv-cache-dtype fp8_e4m3 `
    --mamba-ssm-dtype bfloat16 `
    --mamba-radix-cache-strategy extra_buffer_lazy `
    --radix-eviction-policy slru `
    --enable-priority-scheduling `
    --disable-priority-preemption `
    --schedule-low-priority-values-first `
    --max-running-requests 12 `
    --max-mamba-cache-size 48 `
    --context-length 65536 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.88 `
    --host 0.0.0.0 --port 30000
```

### Qwen3.8-27B W4A16

Poids seuls en 4 bits (Red Hat), cache en fp8 : 168 049 tokens, deux
participants LLM en temps réel (`exps/sglang_lot/`, 27 novembre 2026). Fiche
`data/modeles/qwen3.8-27b-int4.toml`. Le cache en NVFP4 calcule faux pour ce
modèle (`exps/cache_ecarts/`, étape P).

Quand les requêtes en cours dépassent ce cache, le serveur s'effondre au
lieu de ralentir : douze séquences de 20 à 25 000 tokens (le juge, 18
questions posées ensemble, 7 décembre) l'ont rempli ; après trois retraits,
il a passé cinquante minutes à recalculer par morceaux de 2 048 tokens,
sans réutiliser le cache, une centaine de milliers de tokens en attente, et
à générer 7 tokens/s au lieu de 700 (`exps/juge/essais.md`). Garder la
somme des longueurs des séquences simultanées sous ce plafond, avec de la
marge.

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 -e HF_TOKEN `
  -v hf-cache:/root/.cache/huggingface `
  -v sglang-cache:/root/.cache/sglang `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path RedHatAI/Qwen3.8-27B-INT4 `
    --trust-remote-code `
    --attention-backend flashinfer `
    --kv-cache-dtype fp8_e4m3 `
    --mamba-ssm-dtype bfloat16 `
    --mamba-radix-cache-strategy extra_buffer_lazy `
    --radix-eviction-policy slru `
    --enable-priority-scheduling `
    --disable-priority-preemption `
    --schedule-low-priority-values-first `
    --max-running-requests 12 `
    --max-mamba-cache-size 48 `
    --context-length 65536 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.88 `
    --host 0.0.0.0 --port 30000
```

### Qwen3.8-27B, précision élevée

État récurrent en fp32, cache dans la précision du modèle (bf16). Charge
réduite pour tenir en mémoire ; environ 4 tokens/s, assez pour les
expériences de qualité seulement.

```powershell
docker run --rm --gpus all --ipc=host -p 30000:30000 `
  -v hf-cache:/root/.cache/huggingface `
  lmsysorg/sglang:latest `
  sglang serve `
    --model-path nvidia/Qwen3.8-27B-NVFP4 `
    --trust-remote-code `
    --attention-backend flashinfer `
    --mamba-ssm-dtype float32 `
    --mamba-radix-cache-strategy extra_buffer_lazy `
    --radix-eviction-policy slru `
    --enable-priority-scheduling `
    --disable-priority-preemption `
    --schedule-low-priority-values-first `
    --max-running-requests 6 `
    --max-mamba-cache-size 24 `
    --context-length 32768 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.88 `
    --host 0.0.0.0 --port 30000
```

### Qwen3.6-35B-A3B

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
    --enable-priority-scheduling `
    --disable-priority-preemption `
    --schedule-low-priority-values-first `
    --max-running-requests 16 `
    --max-mamba-cache-size 80 `
    --context-length 65536 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.88 `
    --host 0.0.0.0 --port 30000
```

## Télécharger un modèle à part

Le premier lancement télécharge le modèle dans le volume Docker `hf-cache`
(il y reste d'un lancement à l'autre). Pour le télécharger à part, avec la
progression visible et reprise en cas de coupure :

```powershell
docker run --rm -it -v hf-cache:/root/.cache/huggingface lmsysorg/sglang:latest `
  hf download nvidia/Gemma-4-26B-A4B-NVFP4
```

(`huggingface-cli download` si la commande `hf` n'existe pas. Si l'accès est
refusé : accepter la licence sur la page du modèle, et passer un jeton de
lecture par `-e HF_TOKEN=<jeton>`, ici et au lancement du serveur.)

## Vérifier quel serveur tourne

```powershell
python exps/serveur_info.py
```

Affiche le modèle servi, les précisions (`kv_cache_dtype`, `mamba_ssm_dtype`),
la charge et si les priorités sont actives. Utile après un changement de
serveur : le nom du modèle seul ne distingue pas deux configurations.

## Le serveur lancé par l'optimiseur

Avec `--serveurs`, l'optimiseur lance lui-même les serveurs, en arrière-plan,
dans un conteneur nommé `jidar-sglang` (sans terminal à lui, donc sans
Ctrl+C) ; il le laisse tourner quand il s'arrête. Pour le voir, suivre son
journal ou l'arrêter, dans PowerShell :

```powershell
docker ps                          # ce qui tourne (le serveur : jidar-sglang)
docker logs -f --tail 50 jidar-sglang   # son journal (Ctrl+C pour sortir)
docker stop jidar-sglang           # l'arrêter
docker rm -f jidar-sglang          # l'arrêter et le supprimer, s'il résiste
```

Pendant une optimisation, arrêter d'abord l'optimiseur (Ctrl+C dans son
terminal), puis le serveur : l'optimiseur relance un serveur qui meurt
(trois fois au plus).

Arrêter le conteneur ne rend pas toute la mémoire vive : Docker Desktop
tourne dans une machine virtuelle WSL 2 (`VmmemWSL` dans le Gestionnaire des
tâches) qui garde en cache les fichiers lus — les poids des modèles, une
quinzaine de gigaoctets chacun — et ne les rend pas d'elle-même à Windows.
Pour tout rendre : quitter Docker Desktop, puis `wsl --shutdown`.

## Utiliser le serveur

- **Démo des participants LLM** (Yoko et Zorro face à une MJ scriptée) :
  `uv run python demos/demo_llm.py --temps-reel --duree 45` ; sans
  `--temps-reel`, en temps virtuel ; `--details` affiche chaque décision,
  `--prompt` le prompt de Yoko.
- **Relais** : `python exps/relai.py` exécute les expériences que Claude dépose
  dans `exps/jobs/` (voir sa docstring) ; la démo y est lançable par
  `exps/participant_llm/demo.py`. Les travaux sont nommés `<n>-<nom>.json`,
  n croissant (le suivant du plus grand déjà dans `exps/jobs/`), et écrits
  d'abord en `.tmp` puis renommés. Le relais lance les scripts avec son
  propre Python, sans uv : un script qui importe `jidar` et passe par le
  relais ajoute lui-même `src/` à son chemin d'import (comme
  `exps/qualite_jeu/discipline.py`).
- **Expériences** (voir leurs README) :
  - performance : `python exps/sglang_lot/bench.py` ;
  - qualité de jeu : `python exps/qualite_jeu/qualite.py` ;
  - priorités et annulation : `python exps/sglang_priorite/test.py` (avec
    `--max-running-requests 2` au lancement du serveur, pour ce test seulement) ;
  - découpage du tokenizer : `python exps/tokenisation/espaces.py` ;
  - ce que l'adaptateur suppose du serveur : `python exps/sglang_verifs/verifs.py`,
    et pour toute fiche ou tout nouveau modèle, la fin de tour vérifiée comme
    au démarrage du participant : `python exps/sglang_verifs/fin_de_tour.py` ;
  - probabilités selon l'état du cache : `python exps/cache_probas/mesure.py`
    (vide le cache du serveur : pas pendant une partie).

## Ce que font les options

| Option | Rôle |
|---|---|
| `--rm` | supprime le conteneur à l'arrêt (le modèle téléchargé reste dans `hf-cache`) |
| `--gpus all --ipc=host` | accès à la carte graphique, mémoire partagée pour SGLang |
| `-p 30000:30000` | le serveur répond sur `http://localhost:30000` |
| `-v hf-cache:/root/.cache/huggingface` | volume où sont gardés les modèles téléchargés |
| `--kv-cache-dtype fp8_e4m3` | cache des contextes en 8 bits : deux fois plus de tokens en mémoire. Avec l'export NVFP4 de Gemma, `auto` reprend déjà ce fp8 ; `bfloat16` force la pleine précision, sans changer le bruit des probabilités dû à l'état du cache (`doc/service-llm.md`, § 9) |
| `--mamba-ssm-dtype` | précision de l'état récurrent des modèles hybrides (Qwen, Nemotron) |
| `--swa-full-tokens-ratio 0.15` | part de la mémoire pour les couches d'attention complète de Gemma (les autres ont une fenêtre glissante) |
| `--radix-eviction-policy slru` | garde en cache les débuts de prompt les plus réutilisés (les troncs communs) |
| `--mamba-radix-cache-strategy extra_buffer_lazy` | cache de préfixes pour les modèles hybrides |
| `--enable-priority-scheduling`, `--disable-priority-preemption`, `--schedule-low-priority-values-first` | priorités par échéance, sans interruption des requêtes en cours (conception 7.2) |
| `--max-running-requests` | requêtes traitées en même temps |
| `--context-length` | taille maximale d'un contexte |
| `--chunked-prefill-size 2048` | calcule les longs prompts par morceaux, sans bloquer les autres requêtes |
| `--mem-fraction-static 0.84` | part de la mémoire de la carte prise par SGLang ; ne pas monter (l'affichage Windows et les autres applications en utilisent : à 0,88, débordement en mémoire partagée, voir plus haut) |

## Si le serveur paraît lent

Le banc d'essai donne une référence rapide (moins d'une minute) :

```powershell
python exps/sglang_lot/bench.py --sizes 12000 --participants 5 --modes groupe
```

Avec Gemma, attendu : un contexte de 12 000 tokens calculé en 0,6 s environ
(sauf le premier, plus long), un lot groupé autour de 150 ms. Le 13 novembre
2026, tout était environ 4 fois plus lent (contexte en 2,5 s, lot à 500 ms),
la carte à 100 % d'utilisation mais à 170-210 W sur 575 W, en état P1 ; la
configuration du serveur était pourtant identique. Un redémarrage du PC a
tout rétabli.
