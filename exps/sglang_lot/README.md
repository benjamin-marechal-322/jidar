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
    --mamba-radix-cache-strategy extra_buffer `
    --max-running-requests 16 `
    --max-mamba-cache-size 80 `
    --max-total-tokens 150000 `
    --context-length 65536 `
    --chunked-prefill-size 2048 `
    --mem-fraction-static 0.9 `
    --host 0.0.0.0 --port 30000
```

- `--max-running-requests 16` : P × M = 10 branches plus une génération, avec de
  la marge ; chaque requête en cours réserve 5 emplacements d'état (stratégie
  `extra_buffer`), d'où `--max-mamba-cache-size 80` (16 × 5).
- `--mamba-ssm-dtype bfloat16` : un emplacement d'état pèse 78 Mo en bf16 contre
  154 Mo en fp32 ; 80 emplacements font 6,3 Go. La qualité en bf16 est à
  valider (la doc de SGLang la présente comme un compromis à vérifier).
- `--max-total-tokens 150000` : cache KV de 150 000 tokens, environ 4,9 Go en
  fp8 — deux troncs de 50 000 tokens et les branches. Fixé explicitement parce
  que la formule de répartition de SGLang suppose des requêtes indépendantes,
  alors que les nôtres partagent leur tronc.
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

À vérifier dans le journal de démarrage : les lignes `max_running_requests`
(ne doit pas être abaissé sous 16), `max_total_num_tokens`, et la taille du
cache d'état (`max_mamba_cache_size`, `ssm_state size`). En cas de manque de
mémoire au démarrage (l'affichage Windows utilise aussi la carte), baisser
`--mem-fraction-static` à 0,88 ou `--max-total-tokens` à 120000.

## Lancer la mesure

```
python exps/sglang_lot/bench.py --url http://localhost:30000
```

Options utiles : `--sizes 2000,10000,30000,50000` (taille des troncs en tokens),
`--participants 2`, `-m 5`, `--reps 10`, `--modes texte,tokens,groupe`. Le script n'utilise
que la bibliothèque standard. Les résultats détaillés sont écrits dans `results/` (non
commité).

## Ce qui est mesuré

Pour chaque taille de tronc, avec P participants aux contextes distincts :

- **tronc froid** : mise en cache d'un contexte jamais vu ;
- **lot**, selon trois modes d'envoi : `texte` (une requête par branche, en texte, le
  serveur retokenise tout), `tokens` (une requête par branche, en tokens), `groupe` (une
  requête par participant contenant ses M branches) ; on relève la latence du lot entier
  (P × M réponses) et le nombre de tokens réellement calculés (prompt moins cache) ;
- **masse des numéros** : probabilité totale des tokens « 1 », « 2 », « 3 » au premier
  token de réponse ; contrôle grossier que la lecture des probabilités fonctionne (le
  contenu étant synthétique, la valeur elle-même n'a pas de sens) ;
- **lot pendant une génération** : latence d'un lot pendant qu'un participant génère ;
- **génération seule** : délai avant le premier token et débit ;
- **résidence** : les P troncs sont-ils encore en cache à la fin.

Critère principal : la latence d'un lot doit rester sous la durée de sa diffusion, M ticks
(0,5 s pour M = 5 et des ticks de 0,1 s), y compris pendant une génération.
