# Expérience : les limites de SGLang face à une partie entière

But : trouver ce qui fait mourir le serveur SGLang (Gemma 4 26B A4B, commande de
`doc/serveurs.md`) au bout de deux minutes de jeu pendant les essais d'optimisation
1 à 3 (`exps/optimisation/resultats/`, journal « serveur injoignable : arrêt »).

Ce que l'on sait au 29 novembre 2026 :

- le banc d'essai des lots (`exps/sglang_lot/`) tient à cinq participants et
  30 000 tokens (lots de 200 à 270 ms), sans régularité de durée : dix lots par
  taille, quelques secondes de charge.
- La partie réelle envoie, en permanence et pendant des minutes :
  - par tour (une demi-seconde de jeu), **une requête groupée par participant**
    (cinq branches, `token_ids_logprob`, `top_logprobs_num` 20, priorité croissante) ;
  - **des générations de 16 tokens contrainte par expression régulière** (le jeu
    de caractères de la fiche) pour la parole et les pensées — la contrainte par
    expression régulière n'est testée par aucun banc d'essai ;
  - **le fil d'enregistrement** (`recording.py`) : une vingtaine de détokenisations
    par seconde, en grande partie courtes, de loin en loin le prompt entier.
- Le serveur meurt après environ deux minutes de charge réelle, avec un contexte
  de 10 000 à 15 000 tokens par participant (mesuré dans l'enregistrement
  `essai3/candidats/g00-conteur/parties/train-de-minuit.json.gz` : prompts de
  8 000 à 11 000 mots à la frontière 81) — loin de la capacité du cache
  (318 000 tokens) : ce n'est probablement pas une simple pression mémoire.

Le script `limites.py` reproduit cette charge (cinq participants, contextes qui
croissent de 70 tokens par tour à partir de 3 000, générations contrainte, fil de
détokenisations) et la soutient jusqu'à `--duree` secondes. Il note :

- l'instant de la mort du serveur, s'il meurt (connexions refusées ou coupées, ou
  cinq pannes consécutives), et l'état de la charge à cet instant (tour, taille
  des contextes, requêtes en vol) ;
- les latences par phase (lot, génération, enregistrement) : médiane et pire cas ;
- les pannes, horodatées, et l'issue (code de sortie 1 si mort, 0 sinon).

Le rapport est écrit dans `resultats/limites-<horodatage>.json` (non commité).

## Lancer

Serveur Gemma lancé (commande de `doc/serveurs.md`), ninfer coupé :

```powershell
python exps/limites_sglang/limites.py --url http://localhost:30000
```

La charge par défaut dure dix minutes (`--duree 600`). Pour vérifier vite si la
mort se reproduit au même instant que les essais d'optimisation (environ deux
minutes) :

```powershell
python exps/limites_sglang/limites.py --duree 150
```

Variantes utiles :

- `--sans-enregistrement` : sans le fil de détokenisations (pour savoir si c'est
  lui qui déborde le serveur) ;
- `--segments 0` : sans les générations contrainte (pour savoir si c'est la
  contrainte qui le tue) ;
- `--contexte 10000 --croissance 0` : contextes fixes, pour isoler la charge
  répétée de la croissance.

Le script ne lance jamais le serveur : il suppose qu'il tourne sur le port donné.
S'il meurt pendant l'épreuve, le conteneur Docker s'arrête (le journal du
serveur — la fin de la console Docker — fait foi de la cause : à conserver pour
chaque mort).

## Ce qui n'est pas reproduit

Le contenu des prompts (du texte synthétique, pas un vrai transcript), le gabarit
de chat (les contextes sont envoyés en tokens tels quels, sans l'ouverture de
réponse), et les pensées (pas de reprise de flux). La charge réseau, la forme des
requêtes et la croissance des contextes le sont.
