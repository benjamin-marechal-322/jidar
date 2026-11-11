# Expérience : SGLang face aux lots de la phase 4a

But : savoir si SGLang, avec le modèle choisi, tient le rythme exigé par la spec III.2 sur la
machine de Benjamin (RTX 5090, 32 Go). Contexte et attentes envers le service LLM : voir la
discussion de la phase 4a (forme A : gabarit appliqué chez nous, prompt envoyé en tokens ;
interface de type `fork` entre participant et service).

## Lancer le serveur (Docker, Windows)

SGLang demande un checkpoint au format Hugging Face (safetensors, `config.json`, fichiers du
tokenizer) ; l'artefact `.ninfer` ne convient pas.

```powershell
docker run --gpus all --ipc=host -p 30000:30000 `
  -v D:\models:/models `
  lmsysorg/sglang:latest `
  python3 -m sglang.launch_server --model-path /models/<dossier-du-modele> `
  --host 0.0.0.0 --port 30000 --context-length 65536
```

À vérifier dans le journal de démarrage : que la carte et le format NVFP4 sont pris en
charge, la place laissée au cache (ligne indiquant le nombre maximal de tokens du cache), et
que le cache de préfixes (radix cache) est actif. Le chargement est plus rapide si les poids
sont sur le système de fichiers de WSL ou dans un volume Docker plutôt que sur un disque
Windows monté.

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
