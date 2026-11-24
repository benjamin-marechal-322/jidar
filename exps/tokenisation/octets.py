"""Ce que la règle de tokenisation (conception 7.3) suppose du tokeniseur et du
détokeniseur du modèle servi, vérifié par le service tel que le participant
l'utilise :

1. les caractères de la contrainte de la fiche : lesquels le tokeniseur coupe
   en plusieurs tokens (octets), seuls ou après une espace — une frontière de
   tick peut alors tomber au milieu d'un caractère, dont la tranche se
   détokenise en U+FFFD ;
2. l'aller-retour `detokenize(tokenize(texte)) == texte`, sur lequel repose la
   retokenisation des pensées ;
3. le découpage des blancs avant un saut de ligne (« Vous \\n<agir> »).

Usage (relais) : `{"script": "tokenisation/octets.py", "args": ["--fiche", "…"]}`.
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]

from jidar.inference import SGLangService  # noqa: E402
from jidar.participants.llm.sheet import ModelSheet  # noqa: E402

ROUND_TRIPS = [
    " ?", " !", " ;", " :", " ,", "Quoi ?", "l' autre", "aujourd’hui", "« Bonjour »",
    "Bon… et toi ?", " — Oui.", "Œuvre, cœur, Ève, À demain.", "a  b", " fin ",
    " et puis", "Non.\nSuite", "Vous \n<agir>",
]
BLANKS = ["Vous \n<agir>", "Vous  \n\n[Silence", "Vous\n<agir>", "oui ?\n", "oui ? \n"]


def characters(constraint: str) -> list[str]:
    """Les caractères de la classe de la contrainte (`[…]*`), intervalles
    développés."""
    body = re.fullmatch(r"\(?\s?\(?\[(.*)\]\*\)?\??", constraint)
    assert body, constraint
    pattern = re.compile("[" + body.group(1) + "]")
    return [chr(c) for c in range(0x20, 0x2200) if pattern.fullmatch(chr(c))] + [" "]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--fiche", required=True)
    args = parser.parse_args()
    sheet = ModelSheet.load(Path(args.fiche))
    service = SGLangService(args.url)
    print(f"Serveur : {service.server_info().get('model_path')}")

    print("\n1. Caractères de la contrainte coupés en plusieurs tokens")
    split = []
    for char in characters(sheet.constraint or "[ ]*"):
        if char in "\n":
            continue
        for text in (char, " " + char):
            ids = service.tokenize(text)
            pieces = [service.detokenize([i]) for i in ids]
            if any("�" in p for p in pieces):
                split.append((text, len(ids)))
    print(f"   {len(split)} cas : " + ", ".join(f"{t!r} ({n})" for t, n in split))

    print("\n2. Aller-retour detokenize(tokenize(texte))")
    for text in ROUND_TRIPS:
        back = service.detokenize(service.tokenize(text))
        print(f"   {'ok ' if back == text else 'ÉCART'} {text!r}" + ("" if back == text
                                                                    else f" -> {back!r}"))

    print("\n3. Blancs avant un saut de ligne")
    for text in BLANKS:
        ids = service.tokenize(text)
        print(f"   {text!r} -> {' | '.join(repr(service.detokenize([i])) for i in ids)}")


if __name__ == "__main__":
    main()
