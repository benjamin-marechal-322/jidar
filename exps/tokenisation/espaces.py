"""Où le tokenizer du modèle servi place-t-il les espaces : en début de token
(« ▁mot », « Ġmot ») ou en fin ? Affiche le découpage de quelques textes, pour
choisir où couper le pré-remplissage et les morceaux tokenisés à part.

Usage : `python exps/tokenisation/espaces.py [--url http://localhost:30000]`.
"""

import argparse
import http.client
import json
from urllib.parse import urlparse

TEXTS = [
    "Je pense que",
    "Je pense que ",
    " que",
    "que ",
    "[Yoko parle] Je pense que",
    "dans le noir, si ?\n[Silence 5.0 s]\n[Yoko parle]",
    "[Yoko parle] Je pense que <ta parole>",
    "Bonjour !",
    # fins de phrase et retours à la ligne (jonctions du gabarit et du transcript)
    "Consignes.\n\nSuite",
    "fin de phrase.\n[Silence 1,0 s]",
    "\n[Yoko parle] Je",
    "Bonjour.\n\n",
]


def post(host, port, path, body):
    conn = http.client.HTTPConnection(host, port, timeout=60)
    conn.request("POST", path, body=json.dumps(body).encode(),
                 headers={"Content-Type": "application/json"})
    out = json.loads(conn.getresponse().read())
    conn.close()
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    args = parser.parse_args()
    url = urlparse(args.url)
    host, port = url.hostname, url.port or 80
    for text in TEXTS:
        ids = post(host, port, "/tokenize", {"prompt": text, "add_special_tokens": False})["tokens"]
        pieces = [post(host, port, "/detokenize", {"tokens": [i], "skip_special_tokens": False})
                  ["text"] for i in ids]
        print(f"{text!r}\n  -> {' | '.join(repr(p) for p in pieces)}")
    # un même mot avec et sans espace devant : deux tokens différents ?
    for word in ("que", "parle", "Silence"):
        a = post(host, port, "/tokenize", {"prompt": word, "add_special_tokens": False})["tokens"]
        b = post(host, port, "/tokenize", {"prompt": " " + word,
                                           "add_special_tokens": False})["tokens"]
        print(f"{word!r} : {a} ; {' ' + word!r} : {b}")


if __name__ == "__main__":
    main()
