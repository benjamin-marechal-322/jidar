"""Fabrique des textes où le modèle parle lui-même longuement : chaque prompt
réel de `textes/` (gabarit de Gemma 4), sa réponse, puis une demande de récit
détaillé et la réponse du modèle, enregistrés dans `textes/<nom>-recit.txt`.

Les positions mesurées par `mesure.py` tombent alors dans un tour du modèle :
un modèle instruit n'est entraîné qu'à prédire ses propres tours, et ses
prédictions dans un tour utilisateur sont hors de son domaine. Les textes ne
sont produits qu'une fois (puis commités) : toutes les configurations et tous
les serveurs mesurent ensuite les mêmes. Usage :
`python exps/cache_ecarts/generer_textes.py [--url http://localhost:30000]`."""

import argparse
import sys
from pathlib import Path

from serveur import Server

HERE = Path(__file__).resolve().parent
REQUEST = ("Avant de continuer, raconte en détail, avec tes mots, tout ce qui s'est passé à "
           "la table depuis le début, puis décris longuement chaque participant tel que tu le "
           "perçois : son caractère, sa manière de jouer, ce qu'il cherche.")
TURN = "<turn|>\n<|turn>user\n{request}<turn|>\n<|turn>model\n<|channel>thought\n<channel|>"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--longueur", type=int, default=700, help="tokens du récit, au plus")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    server = Server(args.url)
    for path in sorted((HERE / "textes").glob("*.txt")):
        if path.stem.endswith("-recit"):
            continue
        prompt = path.read_text(encoding="utf-8")
        answer = server.generate(server.tokenize(prompt), max_new_tokens=64)["text"]
        head = prompt + answer + TURN.format(request=REQUEST)
        out = server.generate(server.tokenize(head), max_new_tokens=args.longueur)
        story = out["text"]
        target = path.with_name(f"{path.stem}-recit.txt")
        target.write_text(head + story, encoding="utf-8", newline="\n")
        size = len(server.tokenize(story))
        print(f"{target.name} : réponse {answer!r}, récit de {size} tokens "
              f"({out['meta_info'].get('finish_reason')})")


if __name__ == "__main__":
    main()
