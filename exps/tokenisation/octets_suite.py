"""Une génération contrainte peut-elle commencer au milieu d'un caractère ?

Le flux de génération continue (conception 7.4) reprend, à chaque génération,
le prompt de départ suivi des tokens bruts déjà générés. Si ceux-ci finissent
sur les premiers octets d'un caractère écrit en plusieurs tokens (l'espace fine
U+202F chez Gemma : trois tokens), la génération suivante doit commencer par
les octets qui le complètent. La contrainte de caractères de la fiche,
appliquée par le serveur à chaque génération en repartant de zéro, le
permet-elle ?

Pour un prompt qui finit sur 1 ou 2 des octets du caractère, on génère quelques
tokens à température nulle, avec la contrainte de la fiche (jeu seul, comme une
continuation), puis sans contrainte, et on affiche les tokens rendus et le
texte obtenu, octets en suspens compris.

Usage (relais) : `{"script": "tokenisation/octets_suite.py", "args": ["--fiche", "…"]}`.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]

from jidar.inference import CancelToken, Sampling, SGLangError, SGLangService  # noqa: E402
from jidar.participants.llm.sheet import ModelSheet  # noqa: E402
from jidar.participants.llm.stream import Stream, TokenTexts, extend  # noqa: E402

#: Le caractère étudié, et le texte qui le précède.
CHAR = " "
BEFORE = " Tu es vraiment sûr de toi"
AFTER = " ?"


def show(service, tokens):
    return " | ".join(ascii(service.detokenize([t])) for t in tokens)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--fiche", required=True)
    args = parser.parse_args()
    sheet = ModelSheet.load(Path(args.fiche))
    service = SGLangService(args.url)
    skeleton = service.chat_skeleton(sheet.template_options, sheet.end_token, sheet.reply_suffix)
    print(f"Serveur : {service.server_info().get('model_path')}")
    char = service.tokenize(CHAR)
    print(f"{ascii(CHAR)} -> {len(char)} tokens : {show(service, char)}")
    if len(char) < 2:
        print("le caractère tient en un token : rien à étudier avec ce modèle")
        return
    user = ("Réponds par une seule phrase, en typographie française soignée : "
            "une espace fine insécable avant le point d'interrogation.")
    prompt = [*service.tokenize(skeleton.before_system + "Tu es un assistant."
                                + skeleton.system_to_user + user + skeleton.user_to_assistant)]
    # la phrase attendue, écrite entièrement : le modèle doit vouloir la suite
    whole = service.tokenize(BEFORE + CHAR + AFTER)
    print(f"phrase entière : {show(service, whole)}")
    head = service.tokenize(BEFORE)
    constraint = sheet.constraint or r"[^\n]*"
    family = "[\u2013\u2014\u2026\u2019\u2018\u201c\u201d\u202f]"  # E2 80 …, dans le jeu
    print("\n--- le caractère est-il générable sous contrainte ? (prompt : …toi)")
    for label, rule in (("contrainte forcée U+202F puis ?", "\u202f\\?"),
                        ("contrainte de la fiche", constraint),
                        ("premier caractère de la famille E2 80, puis le jeu",
                         family + constraint)):
        out = service.generate(service.context(prompt), head, 6, Sampling(0.0), rule,
                               None, CancelToken())
        text = service.detokenize([*head, *out.tokens])[len(BEFORE):]
        print(f"  {label} : {show(service, out.tokens)} ; texte {ascii(text)}")
    texts = TokenTexts(service)
    print("\n--- l'option C : la famille des octets en suspens, puis la génération")
    for kept in range(1, len(char)):
        family = texts.family(char[:kept], constraint)
        print(f"  {kept} octet(s) : famille {ascii(family)}")
        stream = Stream(tuple(prompt), list(head), lead=tuple(char[:kept]))
        extend(service, texts, stream, 1, Sampling(0.0), constraint, None, CancelToken())
        text = service.detokenize(stream.raw)[len(BEFORE):]
        print(f"      génération d'un token demandée : {show(service, stream.raw[len(head):])}"
              f" ; texte {ascii(text)}")
    for kept in range(1, len(char)):
        suffix = [*head, *char[:kept]]
        print(f"\n--- prompt qui finit sur {kept} octet(s) du caractère :"
              f" …{show(service, suffix[-3:])}")
        for label, rule in (("contrainte (jeu seul)", constraint), ("sans contrainte", None)):
            try:
                out = service.generate(service.context(prompt), suffix, 6, Sampling(0.0), rule,
                                       None, CancelToken())
            except SGLangError as error:
                print(f"  {label} : erreur du serveur : {error}")
                continue
            text = service.detokenize([*suffix, *out.tokens])[len(BEFORE):]
            completes = list(out.tokens[: len(char) - kept]) == char[kept:]
            print(f"  {label} : {show(service, out.tokens)}")
            print(f"      texte après « {BEFORE.strip()} » : {ascii(text)} ;"
                  f" caractère complété : {'oui' if completes else 'non'}")


if __name__ == "__main__":
    main()
