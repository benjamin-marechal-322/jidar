"""Fabrique des textes où le modèle parle lui-même longuement, avec le modèle
que sert le serveur : pour chaque prompt réel de `textes/` (écrit au gabarit de
Gemma 4), la même conversation au gabarit de chat du modèle (consignes,
transcript et question), sa réponse, puis une demande de récit détaillé et le
récit du modèle. Enregistrés dans `textes/<modèle>/<nom>-recit.txt`.

Les positions mesurées par `mesure.py --recits` tombent alors dans un tour du
modèle : un modèle instruit n'est entraîné qu'à prédire ses propres tours, et
ses prédictions dans un tour utilisateur sont hors de son domaine. Les textes
ne sont produits qu'une fois par modèle (puis commités) : toutes les
configurations d'un même modèle mesurent ensuite les mêmes. Usage :
`python exps/cache_ecarts/generer_textes.py [--url http://localhost:30000]`."""

import argparse
import sys
from pathlib import Path

from serveur import Server

HERE = Path(__file__).resolve().parent
SHORT = 450  # récit trop court pour la région mesurée par défaut (400 tokens)
REQUEST = ("Avant de continuer, raconte en détail, avec tes mots, tout ce qui s'est passé à "
           "la table depuis le début, puis décris longuement chaque participant tel que tu le "
           "perçois : son caractère, sa manière de jouer, ce qu'il cherche.")


def conversation(prompt: str) -> list[dict]:
    """Les consignes et le message de l'utilisateur d'un prompt écrit au
    gabarit de Gemma 4 ; un début de réponse imposé (la parole, `<parler>`)
    est laissé de côté."""
    system = prompt.split("<|turn>system\n", 1)[1].split("<turn|>", 1)[0]
    user = prompt.split("<|turn>user\n", 1)[1].split("<turn|>", 1)[0]
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--longueur", type=int, default=700, help="tokens du récit, au plus")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    server = Server(args.url)
    folder = HERE / "textes" / server.model()
    folder.mkdir(exist_ok=True)
    for path in sorted((HERE / "textes").glob("*.txt")):
        messages = conversation(path.read_text(encoding="utf-8"))
        answer = server.generate(server.render(messages), max_new_tokens=64)["text"].strip()
        messages += [{"role": "assistant", "content": answer},
                     {"role": "user", "content": REQUEST}]
        head = server.render(messages)
        out = server.generate(head, max_new_tokens=args.longueur)
        text = server.detokenize(head) + out["text"]
        target = folder / f"{path.stem}-recit.txt"
        target.write_text(text, encoding="utf-8", newline="\n")
        size = len(server.tokenize(text)) - len(head)
        print(f"{target.relative_to(HERE)} : réponse {answer[:80]!r}, récit d'environ "
              f"{size} tokens ({out['meta_info'].get('finish_reason')})")
        if size < SHORT:
            print(f"  attention : récit plus court que la région mesurée par défaut ({SHORT}) ;"
                  " les mesures déborderont dans le tour utilisateur")


if __name__ == "__main__":
    main()
