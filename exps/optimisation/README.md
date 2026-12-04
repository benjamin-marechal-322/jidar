# Optimisation des réglages de jeu par le modèle

**But.** Faire chercher par le modèle du serveur lui-même de meilleures
consignes, de meilleurs profils et de meilleurs réglages de jeu pour une
table entièrement LLM (conception 9) : il écrit des candidats au vu des
meilleurs, chacun est joué sur les mêmes scénarios, puis jugé par le même
modèle, critère par critère. Une génération : un appel décide des intentions
des six candidats, puis six appels, en parallèle, écrivent chacun le sien
(conception 9.4).

**Historique.** Les essais lancés, leur code, leur commande, leur objectif
et leur résultat : `essais.md`, à tenir à jour à chaque essai.

**Lancer**, depuis la racine : un seul argument, le fichier des paramètres
de l'essai, dans `essais/` (commité : c'est la commande exacte de l'essai) :

```
uv run python exps/optimisation/optimiser.py exps/optimisation/essais/essai11.toml
```

Le fichier, en TOML (exemple : `essais/essai11.toml`), ne donne que
`dossier`, obligatoire, et ce qui s'écarte des défauts ; ses chemins partent
de la racine du dépôt ; une clé inconnue arrête tout. Les clés :

- `dossier` : le dossier de l'optimisation (dans `resultats/`, non commité) ;
- `generations` : la dernière génération à mener (2 ; 0 : les seuls départs) ;
- `duree` : secondes de jeu par partie (150) ; `facteur` : borne en temps réel,
  en multiple de la durée (1 : une table doit tenir le temps réel) ;
- `candidats` (6 par génération), `meilleurs` (6 montrés au générateur),
  `contraste` (1 mal classé montré au générateur), `series` (3 séries de
  parties au plus pour un meilleur candidat) ;
- `parties` : une table `[[parties]]` par partie, `scenario` (un nom de
  `data/scenarios/`) et `joueurs` ; par défaut quatre parties, de quatre
  joueurs à un seul (conception 9.3) ;
- `fiche` : le modèle qui joue et écrit les candidats (Gemma) ; `juge` : la
  fiche du modèle qui juge, fait les synthèses et le carnet, s'il n'est pas
  celui qui joue ; `serveurs` (`serveurs.toml`) : l'optimiseur lance lui-même
  le serveur de chaque modèle, et passe de l'un à l'autre quatre fois par
  génération (conception 9.7) ; `url` : l'adresse du serveur ;
- `rapports` : rapports du juge par partie, dont il moyenne les notes (10) ;
- `tout_libre` : laisser tous les réglages au générateur (`false` : la forme
  de la question, le tirage et les tokens par morceau sont fixés par le
  cadre et cachés au générateur, conception 9.2) ;
- `telemetrie` : la télémétrie de la carte et du serveur, dans
  `<dossier>/telemetrie/<horodatage>/` (`true` ; `jidar.telemetrie`,
  `exps/limites_sglang/`) ;
- `carnet` : le carnet de départ d'une optimisation neuve, celui d'une autre
  par exemple ; `depart` : les candidats de départ (fichiers de réglages,
  dossiers de candidats, ou dossiers qui en contiennent ; par défaut
  `depart/` et trois réglages de `data/reglages/`).

Une optimisation interrompue reprend où elle en était quand on relance la
même commande ; son cadre est fixé à sa création, seul `generations` peut
changer.

**Ce qui est produit**, dans le dossier : `resume.md` (le classement de tous
les candidats évalués, par impression d'ensemble, avec leur front de Pareto et leurs notes par axe, et le carnet
d'enseignements), `journal.txt`, et pour chaque candidat ses textes, ses
réglages (`reglages.toml`, utilisable tel quel par `demos/demo_llm.py
--reglages`), son évaluation et l'enregistrement de ses parties, à ouvrir
dans `demos/visionneuse.html`. Les résultats ne sont pas commités
(`resultats/` est ignoré).

**Durée.** Une partie bien réglée se joue en 0,5 à 0,8 fois sa durée
(essai6 du 30 novembre, serveur à `--mem-fraction-static 0.84`), plus une
minute environ de jugement. Avec les défauts (quatre parties de 150 s, neuf
départs, six candidats par génération), compter environ une heure et demie
pour les départs, puis une heure par génération pour les nouveaux candidats,
plus les séries rejouées par les meilleurs (jusqu'à 24 parties de plus au
début, de moins en moins ensuite) : souvent près du double.

**Bruit.** `bruit.py` rejoue un candidat sur chaque partie avec plusieurs
graines et fait juger chaque partie plusieurs fois : l'écart entre graines
et l'écart entre jugements disent combien de parties il faut pour départager
deux candidats. Mesure du 30 novembre (« exemples », 4 parties × 3 graines ×
3 jugements, 150 s) : le juge est quasi déterministe (écart 0,1 sur
l'impression), les parties non (0,5 à 1,3 d'une graine à l'autre, 0,8 en
moyenne) ; avec 4 parties par candidat, il faut environ un point
d'impression d'écart pour départager deux candidats. D'où les séries
rejouées par les meilleurs (conception 9.5).

**Rejuger** (`rejuger.py`, conception 9.6) : quand le juge change, les
parties d'une optimisation se rejugent, sans les rejouer, dans un nouveau
dossier qui se poursuit ensuite comme une autre optimisation :

```
uv run python exps/optimisation/rejuger.py --source exps/optimisation/resultats/essai7 --dossier exps/optimisation/resultats/essai7-rejuge
```

Une partie se rejuge en une demi-minute environ ; six à la fois par défaut
(`--paralleles`). `--meilleurs 12 --avec g00-pense-bete` : les seuls douze
premiers du classement, et le meilleur départ pour référence ; les autres
sont écartés du nouveau dossier. `--serveurs exps/optimisation/serveurs.toml` :
le script lance lui-même le serveur du juge, comme l'optimiseur.

Les dossiers des essais du 29 novembre (cadre sans joueurs) ne se reprennent
pas : recommencer dans un dossier neuf.

**Départs** (`depart/`) : six variantes écrites pour la première génération,
de styles volontairement éloignés — `minimaliste` (le moins de texte
possible), `reglement` (des règles numérotées, des fiches), `conteur` (une
immersion en récit), `exemples` (des extraits de transcript commentés),
`routier` (les trucs d'un vieux joueur, à la première personne),
`pense-bete` (les questions à se poser à chaque tâche) —, plus les réglages
`defaut`, `essai-c15` et `variante-ben01` de `data/reglages/`.
