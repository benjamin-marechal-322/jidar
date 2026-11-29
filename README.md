```
    ▄▄▄▄▄▄              ▄▄▄▄▄▄                ▄▄▄▄▄▄   
   █▀ ██               █▀██▀▀██              █▀██▀▀▀█▄ 
      ██     ▄▄▄   ▄     ██   ██      ▄▄       ██▄▄▄█▀ 
      ██    ▀  ██▀▀      ██   ██    ▄█▀▀█▄     ██▀▀█▄  
 ▄    ██       ██      ▄ ██   ██    ██  ██   ▄ ██  ██  
 ▀█████▀eu     ██      ▀██▀███▀ e   ██▀▀██   ▀██▀  ▀██▀ôle
               ██                 ▄ ██  ██             
            ▄▀▀▀█▄▄▀ntelligence   ▀██▀  ▀█▄█rtificielle
```

Ici, on mêle jeu de rôle et intelligence artificielle, d'où le nom du projet ;)

JIDAR est un projet en cours de développement. Plusieurs objectifs :
- Créer des espaces de jeu réunissant humains et IA.
- Implémenter par LLM des participants IA, pouvant tourner en local.
- Permettre la création et le test en autonomie de scénarios de jdr par des participants IA.

Les deux principaux cas d'usage :
- Un MJ humain teste un scénario one shot avec des joueurs IA.
- Un MJ IA conçoit un scénario, le teste avec des joueurs IA, le peaufine, puis le maîtrise devant un ou plusieurs joueurs humains.


## Documentation

- `doc/specification.md` — ce que les participants perçoivent et font ;
- `doc/conception.md` — structures de données, protocole moteur ↔
  participants, moteur ;
- `doc/moteur-cas.md` — le comportement du moteur, cas par cas ;
- `doc/plan.md` — le découpage en phases ;
- `doc/service-llm.md` — le service d'inférence : attentes, choix, modèles étudiés ;
- `doc/serveurs.md` — lancer les serveurs d'inférence (commandes).

## Développement

Python 3.13 ou plus, et [uv](https://docs.astral.sh/uv/) pour
l'environnement et les dépendances (pytest et ruff, en dépendances de
développement).

```
uv sync                # crée l'environnement
uv run pytest          # les tests : déterministes, sans LLM ni réseau
uv run ruff check      # le style (règles E, F, W, I ; lignes de 100)
```

## Démos

```
uv run python demos/demo_transcript.py    # le transcript : ticks, copies, état du jeu
uv run python demos/demo_speculation.py   # le futur anticipé, vu par chaque participant
uv run python demos/demo_exchange.py      # l'échange moteur ↔ participants, en temps virtuel
uv run python demos/demo_engine.py        # une scène jouée en temps réel
uv run python demos/demo_llm.py           # des participants LLM réels (serveur requis)
```

`demo_llm.py` demande un serveur d'inférence (`doc/serveurs.md`) ; ses options
(`--help`) jouent aussi une table entièrement LLM. Elle finit par la vue
d'ensemble de la partie : tous les événements et annotations, et les pensées
des LLM dans les silences où elles ont lieu (`--vue F` l'écrit dans F, tenu à
jour au fil de la partie). `--enregistrement` enregistre la partie
(dans `parties/`, hors du dépôt) : ouvrir `demos/visionneuse.html` dans un
navigateur pour la revoir frontière par frontière, avec les prompts et les
sorties brutes des LLM (conception 8). `--reprise F [--frontiere N]` reprend
une partie enregistrée, là où elle s'était arrêtée ou à la frontière N de la
visionneuse, consignes et profils changés au besoin (conception 4.7, 8.5).
L'optimisation des consignes, des profils et des réglages de jeu par le
modèle lui-même : `exps/optimisation/` (conception 9). Les expériences sont
dans `exps/`, chacune avec son README.
