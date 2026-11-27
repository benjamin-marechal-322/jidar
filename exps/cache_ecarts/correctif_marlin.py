"""Correctif de SGLang 0.5.23 : réductions déterministes dans les noyaux Marlin.

Lancé dans le conteneur, avant le serveur (commande dans le README, étape O).
Pour une couche aux sorties étroites (moins de 2 048) et aux entrées larges
(2 048 et plus), SGLang fait additionner les morceaux du produit matriciel
par des additions atomiques, dont l'ordre varie d'un calcul à l'autre : deux
calculs identiques ne donnent pas le même résultat. Le commentaire du code dit
cette voie désactivée par défaut, mais le test qui la désactive est écrit
`if not True:` et ne s'exécute jamais. Le correctif la désactive vraiment :
réduction globale, plus lente pour ces couches, mais dans un ordre fixe.

Le conteneur est jetable (`--rm`) : le fichier corrigé disparaît avec lui.
"""

from pathlib import Path

PATH = Path("/sgl-workspace/sglang/python/sglang/srt/layers/quantization/marlin_utils.py")
OLD = "    if not True:\n        maybe_warn_marlin_atomic_add_env()\n        return False"
NEW = "    if True:  # correctif JIDAR : réductions dans un ordre fixe\n        return False"

text = PATH.read_text(encoding="utf-8")
if NEW in text:
    print("correctif_marlin : déjà appliqué")
elif text.count(OLD) == 1:
    PATH.write_text(text.replace(OLD, NEW), encoding="utf-8")
    print("correctif_marlin : appliqué")
else:
    raise SystemExit("correctif_marlin : code inattendu, correctif non appliqué")
