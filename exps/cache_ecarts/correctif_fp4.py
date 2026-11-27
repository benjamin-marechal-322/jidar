"""Correctif de SGLang 0.5.23, pour mesurer le bruit d'un cache en NVFP4 (étape N).

Lancé dans le conteneur, avant le serveur (commande dans le README, étape N) :
le chargement des échelles du cache en 4 bits cherche les couches du modèle
dans `language_model.layers` ; pour Ministral 3 (`Ministral3ForCausalLM`),
elles sont dans `language_model.model.layers`, et le serveur s'arrête au
démarrage. Le correctif descend d'un niveau quand il le faut. Il ne change
rien d'autre : faute d'échelles calibrées dans le checkpoint, SGLang prend 1,0
pour chaque couche, comme il l'aurait fait.

Le conteneur est jetable (`--rm`) : le fichier corrigé disparaît avec lui.
"""

from pathlib import Path

PATH = Path(
    "/sgl-workspace/sglang/python/sglang/srt/layers/quantization/fp4_kv_cache_quant_method.py"
)
OLD = "        attention_layers = []\n        for layer in language_model.layers:"
NEW = (
    '        if not hasattr(language_model, "layers") and hasattr(language_model, "model"):\n'
    "            language_model = language_model.model\n" + OLD
)

text = PATH.read_text(encoding="utf-8")
if NEW in text:
    print("correctif_fp4 : déjà appliqué")
elif text.count(OLD) == 1:
    PATH.write_text(text.replace(OLD, NEW), encoding="utf-8")
    print("correctif_fp4 : appliqué")
else:
    raise SystemExit("correctif_fp4 : code inattendu, correctif non appliqué")
