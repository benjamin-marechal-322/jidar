"""Lance `demos/demo_llm.py` depuis le relais (`exps/relai.py`), qui exécute
les scripts avec l'interpréteur Python où il tourne, sans `uv` : le code du
dépôt est ajouté au chemin d'import. Mêmes options que la démo."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "demos")]

import demo_llm  # noqa: E402

if __name__ == "__main__":
    demo_llm.main()
