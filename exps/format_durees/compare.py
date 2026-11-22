"""Les tests de discipline (`exps/qualite_jeu/discipline.py`) joués sur le
serveur, les durées de silence écrites avec un point puis avec une virgule,
tout le reste identique, plus un passage témoin (voir le README). Usage :
`python exps/format_durees/compare.py [--url http://localhost:30000]`."""

import argparse
import contextlib
import io
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "exps" / "qualite_jeu")]

import discipline  # noqa: E402

import jidar.participants.llm.actions as actions  # noqa: E402
import jidar.transcript.presentation as presentation  # noqa: E402

FORMATS = {
    "point": lambda seconds: f"{seconds:.1f}",
    "virgule": presentation.format_seconds,
}


def flush(url: str) -> None:
    """Vide le cache de préfixe : le passage part d'un état connu
    (`doc/service-llm.md`, § 9)."""
    request = urllib.request.Request(url + "/flush_cache", data=b"", method="POST")
    urllib.request.urlopen(request, timeout=60).read()


def run(url: str, name: str, empty_cache: bool = True) -> str:
    presentation.format_seconds = actions.format_seconds = FORMATS[name]
    if empty_cache:
        flush(url)
    sys.argv = ["discipline.py", "--url", url, "--generations", "0"]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        discipline.main()
    return out.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    outputs = {name: run(args.url, name) for name in FORMATS}
    # témoin : le point de nouveau, sans vider le cache (rempli par le passage
    # précédent) — l'écart dû au seul état du cache
    outputs["point, cache rempli"] = run(args.url, "point", empty_cache=False)
    for other in ("virgule", "point, cache rempli"):
        print(f"\n##### point (cache vidé) contre {other}\n")
        compare(outputs["point"], outputs[other], other)


def compare(reference: str, other: str, label: str) -> None:
    """Affiche les lignes de résultat qui diffèrent, sous leur situation."""
    first, second = reference.splitlines(), other.splitlines()
    differ = 0
    for a, b in zip(first, second, strict=True):
        if a.startswith("==="):
            print(a)
        elif a != b:
            differ += 1
            print(f"  point : {a.strip()}\n  {label} : {b.strip()}")
    print(json.dumps({"comparaison": label, "lignes": len(first), "lignes_differentes": differ}))


if __name__ == "__main__":
    main()
