# Les essais de juges

Chaque lancement de `juger.py` : le code, la commande (le fichier de
paramètres, dans `essais/`), l'objectif et le résultat.

## Juge actuel — à lancer

**Code.** Le juge d'essai11 (rapports par axe, 10 rapports), sans
réflexion.

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/actuel.toml
```

**Objectif.** Le point de départ : ce que le juge actuel fait des exemples
(relève-t-il les travers ? laisse-t-il les témoins ?) et des neuf parties.

**Résultat.** À venir.

## Juge avec réflexion — à lancer

**Code.** Le même juge, qui réfléchit avant chaque rapport (6 000 tokens au
plus, niveau `xhigh`, le défaut de Qwen3.8, tirage conseillé par Qwen pour
la réflexion) ; 5 rapports au lieu de 10, pour un coût comparable.

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/reflexion.toml
```

**Objectif.** La réflexion aide-t-elle le juge à voir ce qui ne se voit pas
au fil du texte (Benjamin, 4 décembre) ? À comparer au juge actuel, avec le
temps et le bruit.

**Résultat.** À venir.

## Juge avec réflexion, rapports à la température 1 — à lancer

**Code.** Le juge avec réflexion, dont les rapports sont tirés comme la
réflexion (température 1, top-k 20, top-p 0,95) au lieu de 0,3.

**Commande.**

```
uv run python exps/juge/juger.py exps/juge/essais/reflexion-t1.toml
```

**Objectif.** Pour voir (Benjamin, 4 décembre) : un rapport plus libre
relève-t-il davantage, et à quel prix en bruit ?

**Résultat.** À venir.
