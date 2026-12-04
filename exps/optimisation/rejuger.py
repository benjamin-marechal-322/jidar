"""Fait rejuger les parties d'une optimisation, sans les rejouer, dans un
nouveau dossier (conception 9.6) : quand le juge a changé, pour que toutes
les notes viennent du même juge. Les enregistrements sont liés plutôt que
copiés quand le système le permet ; le nouveau dossier se reprend ensuite
avec `optimiser.py`, comme n'importe quelle optimisation.

Usage (serveur lancé, voir doc/serveurs.md ; l'optimisation source arrêtée) :
    uv run python exps/optimisation/rejuger.py --source exps/optimisation/resultats/essai7 \
        --dossier exps/optimisation/resultats/essai7-rejuge --meilleurs 12 --avec g00-pense-bete

`--meilleurs N` : les seuls N premiers du classement de la source, et les
candidats de `--avec` ; les autres sont écartés du nouveau dossier.
`--fiche` : la fiche d'un autre modèle qui juge (le serveur le sert), par
exemple `data/modeles/qwen3.8-27b-int4.toml`. `--serveurs` : le fichier des
serveurs (`exps/optimisation/serveurs.toml`) ; le script lance alors lui-même
le serveur du juge, comme `optimiser.py`, au lieu d'exiger qu'il soit lancé.

Interrompu (Ctrl-C, panne), il reprend où il en était : on relance la même
commande. La suite de l'optimisation :
    uv run python exps/optimisation/optimiser.py exps/optimisation/essais/<essai>.toml
(un fichier de paramètres dont `dossier` est le nouveau dossier).
"""

import argparse
import sys
from pathlib import Path

from jidar.inference import SGLangService
from jidar.optimisation.boucle import warnings_to_file
from jidar.optimisation.rejugement import WORKERS, contenders, rejudge
from jidar.optimisation.serveurs import Servers, load_servers
from jidar.participants.llm import ModelSheet


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--source", required=True, help="le dossier de l'optimisation à rejuger")
    parser.add_argument("--dossier", required=True, help="le nouveau dossier")
    parser.add_argument("--paralleles", type=int, default=WORKERS,
                        help="parties jugées en même temps")
    parser.add_argument("--meilleurs", type=int, default=None,
                        help="ne rejuger que les N premiers du classement (tous par défaut)")
    parser.add_argument("--fiche", default=None,
                        help="la fiche du modèle qui juge, s'il n'est pas celui de "
                             "l'optimisation (data/modeles/…)")
    parser.add_argument("--rapports", type=int, default=None,
                        help="rapports du juge par partie (ceux du cadre par défaut)")
    parser.add_argument("--serveurs", default=None,
                        help="le fichier des serveurs (serveurs.toml) : le serveur du juge est "
                             "lancé par le script")
    parser.add_argument("--avec", default="",
                        help="candidats à rejuger en plus, séparés par des virgules")
    args = parser.parse_args()
    source, dest = Path(args.source).resolve(), Path(args.dossier).resolve()
    if source == dest:
        sys.exit("--dossier doit être un autre dossier que --source")
    also = [name.strip() for name in args.avec.split(",") if name.strip()]
    try:
        keep = None
        if args.meilleurs is not None or also:
            keep = contenders(source, args.meilleurs or 0, also)
            print(f"rejugés : {', '.join(keep)}")
    except ValueError as error:
        sys.exit(str(error))
    def make_service() -> SGLangService:
        return SGLangService(args.url, priority=True)
    fiche = Path(args.fiche) if args.fiche else None
    if fiche is not None:
        ModelSheet.load(fiche)  # une fiche illisible arrête tout de suite
    servers = None
    if args.serveurs:
        servers = Servers(load_servers(Path(args.serveurs)), make_service)
        service = servers.service
    else:
        service = make_service()
        served = service.server_info().get("model_path", "?")
        print(f"le serveur sert {served}")
        if fiche is not None and served != ModelSheet.load(fiche).model:
            sys.exit(f"le serveur sert {served}, pas le modèle de {fiche} : "
                     f"lancer le bon serveur, ou --serveurs")
    dest.mkdir(parents=True, exist_ok=True)
    warnings_to_file(dest / "avertissements.log")
    try:
        rejudge(source, dest, service, args.paralleles, keep=keep, judge_fiche=fiche,
                reports=args.rapports, servers=servers)
    except ValueError as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        print("interrompu : relancer la même commande pour reprendre")


if __name__ == "__main__":
    main()
