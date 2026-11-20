"""Découvre le gabarit et le token de fin de tour d'une fiche sur le serveur,
comme le participant LLM au démarrage, et vérifie que l'assemblage par
morceaux redonne le rendu du serveur. Usage :
`python exps/sglang_verifs/fin_de_tour.py [--fiche …] [--fin-de-tour <|turn>] [--url …]`
(`--fin-de-tour` remplace le token de la fiche : un token qui n'est pas un
token de fin du modèle doit être refusé)."""

import argparse
import dataclasses
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from jidar.inference import SGLangService  # noqa: E402
from jidar.participants.llm import DATA_DIR, ModelSheet  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--fiche", default=str(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml"))
    parser.add_argument("--fin-de-tour", default=None)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sheet = ModelSheet.load(args.fiche)
    if args.fin_de_tour is not None:
        sheet = dataclasses.replace(sheet, end_token=args.fin_de_tour)
    service = SGLangService(args.url)
    skeleton = service.chat_skeleton(sheet.template_options, sheet.end_token)
    print(f"gabarit : {skeleton}")
    print(f"token de fin de tour : {sorted(service._end_ids)} "
          f"{[service.detokenize([t]) for t in sorted(service._end_ids)]}")
    server, pieces = service.check_skeleton(sheet.template_options, sheet.end_token)
    print(f"assemblage par morceaux identique au rendu du serveur : {server == pieces}")


if __name__ == "__main__":
    main()
