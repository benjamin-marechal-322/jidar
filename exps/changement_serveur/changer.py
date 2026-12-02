"""Mesure le temps d'un changement de serveur par le pilote de l'optimisation
(conception 9.7) et vérifie qu'il marche : Gemma, puis Qwen, puis Gemma
encore, chacun lancé par `Servers.ensure` avec les commandes de
`exps/optimisation/serveurs.toml`, et interrogé une fois (une génération
courte) pour s'assurer qu'il répond vraiment.

Usage, depuis la racine du dépôt (terminal où HF_TOKEN est défini, ninfer
coupé ; un serveur déjà lancé est arrêté) :
    uv run python exps/changement_serveur/changer.py
"""

import argparse
import time
from pathlib import Path

from jidar.inference import CancelToken, Sampling, SGLangService
from jidar.optimisation.serveurs import Servers, load_servers
from jidar.participants.llm import DATA_DIR, ModelSheet

ROOT = Path(__file__).resolve().parents[2]
FICHES = [DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml",
          DATA_DIR / "modeles" / "qwen3.8-27b-int4.toml",
          DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml"]


def stamp(text: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--serveurs", default=str(ROOT / "exps" / "optimisation" /
                                                  "serveurs.toml"))
    args = parser.parse_args()
    servers = Servers(load_servers(Path(args.serveurs)),
                      lambda: SGLangService(args.url, priority=True), log=stamp)
    stamp(f"au départ, le serveur sert : {servers.served() or 'rien'}")
    times = []
    for fiche in FICHES:
        sheet = ModelSheet.load(fiche)
        started = time.monotonic()
        service = servers.ensure(sheet.model)
        ready = time.monotonic() - started
        skeleton = service.chat_skeleton(sheet.template_options, sheet.end_token,
                                         sheet.reply_suffix)
        prompt = (skeleton.before_system + "Réponds en une phrase." + skeleton.system_to_user
                  + "Dis bonjour à la table." + skeleton.user_to_assistant)
        context = service.context(service.tokenize(prompt))
        try:
            answer = service.generate(context, [], 40, Sampling(0.7), None, None,
                                      CancelToken()).text
        finally:
            service.release(context)
        times.append((sheet.model, ready))
        stamp(f"{sheet.model} : prêt en {ready:.0f} s ; il répond : {answer.strip()!r}")
    print("\nRésumé :")
    for model, ready in times:
        print(f"- {model} : {ready:.0f} s")


if __name__ == "__main__":
    main()
