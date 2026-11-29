# Optimisation des réglages de jeu par le modèle

**But.** Faire chercher par le modèle du serveur lui-même de meilleures
consignes, de meilleurs profils et de meilleurs réglages de jeu pour une
table entièrement LLM (conception 9) : il écrit des candidats au vu des
meilleurs, chacun est joué sur les mêmes scénarios, puis jugé par le même
modèle, critère par critère.

**Lancer** (serveur lancé, voir `doc/serveurs.md`), depuis la racine :

```
uv run python exps/optimisation/optimiser.py --dossier exps/optimisation/resultats/essai1
```

Options : `--generations N` (2 par défaut ; 0 : les seuls départs),
`--candidats` (6 par génération), `--meilleurs` (3 montrés au générateur),
`--scenarios` (noms de `data/scenarios/`, séparés par des virgules ; trois
par défaut), `--duree` (120 s de jeu par partie), `--facteur` (borne en temps
réel : 2 fois la durée), `--fiche` (Gemma par défaut), `--depart` (les
candidats de départ). Une optimisation interrompue reprend où elle en était
quand on relance la même commande ; son cadre est fixé à sa création, seul
`--generations` peut changer.

**Ce qui est produit**, dans le dossier : `resume.md` (le classement de tous
les candidats évalués, fronts de Pareto et notes par axe, et le carnet
d'enseignements), `journal.txt`, et pour chaque candidat ses textes, ses
réglages (`reglages.toml`, utilisable tel quel par `demos/demo_llm.py
--reglages`), son évaluation et l'enregistrement de ses parties, à ouvrir
dans `demos/visionneuse.html`. Les résultats ne sont pas commités
(`resultats/` est ignoré).

**Durée.** Une partie prend au plus deux fois sa durée en temps réel, plus
le jugement ; avec les défauts (trois scénarios, neuf départs, six candidats
par génération), compter jusqu'à deux heures pour les départs, puis une
heure et demie par génération, au pire.

**Départs** (`depart/`) : six variantes écrites pour la première génération,
de styles volontairement éloignés — `minimaliste` (le moins de texte
possible), `reglement` (des règles numérotées, des fiches), `conteur` (une
immersion en récit), `exemples` (des extraits de transcript commentés),
`routier` (les trucs d'un vieux joueur, à la première personne),
`pense-bete` (les questions à se poser à chaque tâche) —, plus les réglages
`defaut`, `essai-c15` et `variante-ben01` de `data/reglages/`.
