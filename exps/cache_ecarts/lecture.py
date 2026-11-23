"""Lecture d'un résultat de `mesure.py`, token par token : le token effectif,
sa probabilité, et ce que le modèle attendait à sa place. Le serveur (même
modèle) sert à décoder les tokens. Usage :
`python exps/cache_ecarts/lecture.py RESULTATS.json [--texte d1-walter]
[--variante froid] [--debut 0] [--nombre 60]` ; `--debut` et `--nombre` comptent
les positions mesurées."""

import argparse
import json
import math
import sys
from pathlib import Path

from serveur import connect


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("resultats", type=Path)
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--texte", default=None, help="défaut : le premier")
    parser.add_argument("--variante", default="froid")
    parser.add_argument("--debut", type=int, default=0, help="première position mesurée lue")
    parser.add_argument("--nombre", type=int, default=60)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    server = connect(args.url)
    run = json.loads(args.resultats.read_text(encoding="utf-8"))
    name = args.texte or next(iter(run["textes"]))
    text = run["textes"][name]
    result = text["variantes"][args.variante]
    tokens = text["tokens"]
    names: dict[str, str] = {}

    def show(token) -> str:
        if str(token) not in names:
            names[str(token)] = server.decode(token)
        return repr(names[str(token)])

    print(f"{name}, {args.variante} : position, token effectif (probabilité), attendus")
    rows = list(zip(result["positions"], result["actual"], result["top"]))
    for position, actual, top in rows[args.debut:args.debut + args.nombre]:
        if actual is None or not top:
            continue
        best = sorted(top.items(), key=lambda item: -item[1])[:3]
        expected = " ".join(f"{show(t)}:{math.exp(lp):.2f}" for t, lp in best)
        print(f"{position:6} {show(tokens[position]):>18} ({math.exp(actual):.3f})  {expected}")


if __name__ == "__main__":
    main()
