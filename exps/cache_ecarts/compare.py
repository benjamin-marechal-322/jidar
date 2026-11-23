"""Compare deux lancements de `mesure.py` : la même variante (par défaut le
calcul à froid) sous deux configurations du serveur, ou sous deux serveurs.
Sert à situer les écarts dus au cache parmi ceux que donne un changement de
calcul sans rapport avec le cache (autres noyaux, autre taille de morceau de
préremplissage, mode déterministe…). Usage :
`python exps/cache_ecarts/compare.py A.json B.json [--a froid] [--b froid]`."""

import argparse
import json
import sys
from pathlib import Path

from ecarts import HEADER, compare, row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("reference", type=Path, help="résultats de référence (json)")
    parser.add_argument("autre", type=Path, help="résultats comparés (json)")
    parser.add_argument("--a", default="froid", help="variante prise dans la référence")
    parser.add_argument("--b", default="froid", help="variante prise dans l'autre")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    runs = [json.loads(path.read_text(encoding="utf-8")) for path in (args.reference, args.autre)]
    for path, run in zip((args.reference, args.autre), runs):
        settings = " ; ".join(f"{k}={v}" for k, v in run["reglages"].items() if v is not None)
        print(f"{path.name} : {settings}")
    print(f"\n{args.a} de la référence contre {args.b} de l'autre")
    print(HEADER)
    reference, other = runs
    for name, text in reference["textes"].items():
        twin = other["textes"].get(name)
        if twin is None:
            print(f"{name:24} absent de l'autre lancement")
        elif twin["tokens"] != text["tokens"] or twin["positions"] != text["positions"]:
            print(f"{name:24} tokens ou positions différents : pas comparable")
        else:
            a, b = text["variantes"][args.a], twin["variantes"][args.b]
            print(row(name, "", compare(a, b)))


if __name__ == "__main__":
    main()
