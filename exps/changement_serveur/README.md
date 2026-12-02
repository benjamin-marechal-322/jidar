# Changement de serveur

**But.** Mesurer combien de temps prend un changement de serveur par le
pilote de l'optimisation (`jidar.optimisation.serveurs`, conception 9.7), et
vérifier qu'il marche sur la machine de Benjamin (Windows, Docker Desktop)
avant de lui confier une nuit. La réponse décide de l'ordre des étapes d'une
génération : deux changements par génération (les séries rejouées vues avec
une génération de retard) ou quatre (vues aussitôt).

**Lancer**, depuis la racine du dépôt, dans un terminal où `HF_TOKEN` est
défini (Qwen), ninfer coupé ; un serveur déjà lancé est arrêté :

```
uv run python exps/changement_serveur/changer.py
```

**Ce qui est mesuré.** Gemma, puis Qwen3.8-27B W4A16, puis Gemma encore,
lancés par `Servers.ensure` avec les commandes de
`exps/optimisation/serveurs.toml` : le temps jusqu'à ce que le serveur
annonce son modèle (arrêt du précédent compris), puis une courte génération
pour s'assurer qu'il répond.
