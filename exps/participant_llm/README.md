# Expérience : les participants LLM en conditions réelles

But : faire tourner les vrais participants LLM (phase 4a, conception 7) sur un
serveur SGLang, et mesurer leurs temps. Le serveur se lance selon
`doc/serveurs.md` (Gemma par défaut).

## Fichiers

- `demo.py` — lance `demos/demo_llm.py` depuis le relais (`exps/relai.py`),
  qui exécute les scripts sans `uv` : ajoute `src/` et `demos/` au chemin
  d'import. Mêmes options que la démo.
- `mesures.py` — la scène de la démo en temps réel (Alice, MJ scriptée ; Yoko
  et Zorro, LLM), chaque appel daté : durée des demandes `ask` et `generate`,
  attente dans la file du participant (en particulier derrière une génération
  du même participant), latence des lots, appels les plus lents.
- `prompt_agir.py` — affiche une question `<agir>` telle que le participant
  LLM la construit, dans une situation de la partie à 5 LLM (Xéna, juste
  après que Vera lui a coupé la parole) ; sans `--url`, avec le double du
  service (le gabarit de chat est alors factice).

## Lancer

```
python exps/participant_llm/mesures.py --duree 60 --graine 3
```

## Résultats (13 novembre 2026, Gemma 4 26B A4B)

Deux passages, 60 s puis 40 s, 2 LLM, lots de 5 ticks :

- `ask` : médiane 130 ms, 90 % sous 230 ms ; latence d'un lot (réponse du
  dernier participant) : médiane 140 ms, 90 % sous 260 ms ; un seul lot au-delà
  de 0,5 s par passage.
- `generate` (16 tokens) : médiane 160 à 180 ms.
- **Aucun `ask` n'a attendu derrière une génération du même participant** :
  le moteur ne pose jamais de lot pendant qu'une génération est en cours (le
  marqueur d'anticipation avance d'un pas à la fois : le lot sur le contenu
  produit, puis la génération au bout du transcript, conception 4.3). La file
  unique par participant (conception 4.6) ne coûte donc rien aujourd'hui ;
  rendre ses appels concurrents ne servira qu'avec le travail de fond de la
  phase 4b.
- Lenteurs ponctuelles : le premier lot (environ 0,7 s : le début du prompt,
  calculé une première fois) ; au premier passage, un `generate` et les `ask`
  simultanés à environ 2,6 s, probablement la compilation de la contrainte de
  génération par le serveur au premier usage (absente au second passage, le
  serveur la garde). À confirmer au prochain démarrage du serveur ; si c'est
  bien cela, une génération de chauffe au démarrage l'évitera en partie.
