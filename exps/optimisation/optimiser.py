"""Optimise les consignes, les profils et les réglages de jeu de la table LLM
par le modèle du serveur lui-même (conception 9) : des candidats de départ,
puis des générations de candidats écrits par le modèle au vu des meilleurs,
chacun joué sur les mêmes scénarios et jugé par le modèle.

Usage (serveur lancé, voir doc/serveurs.md) :

    uv run python exps/optimisation/optimiser.py --dossier exps/optimisation/resultats/essai1
    uv run python exps/optimisation/optimiser.py --dossier … --generations 3

Une optimisation interrompue (Ctrl-C, panne) reprend où elle en était : on
relance la même commande. Son cadre (fiche, parties, durée, effectifs) est
fixé à sa création ; `--generations` peut croître d'une reprise à l'autre.
Le classement est dans `resume.md`, le journal dans `journal.txt`, les
avertissements des participants LLM (question mal comprise…) dans
`avertissements.log` plutôt qu'à la console ; chaque
partie est enregistrée, pour la visionneuse (`demos/visionneuse.html`).
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

from jidar.inference import SGLangService
from jidar.optimisation.boucle import Config, Optimisation, seed_paths, warnings_to_file
from jidar.optimisation.evaluation import GameSpec
from jidar.optimisation.serveurs import Servers, load_servers
from jidar.participants.llm import DATA_DIR
from jidar.telemetrie import Telemetry

HERE = Path(__file__).resolve().parent
#: Les parties de l'évaluation : un scénario et ses joueurs, des tables de
#: deux à cinq participants (conception 9.3). Chaque joueur en joue deux ou
#: trois ; les bavardes ensemble à deux, Zorro le réservé seul face à la MJ.
DEFAULT_GAMES = ("train-de-minuit:Yoko+Zorro+Xéna+Walter,"
                 "station-thalassa:Zorro+Xéna+Walter,"
                 "pont-des-corbeaux:Yoko+Xéna,"
                 "marche-aux-souvenirs:Zorro")
#: Les départs : les variantes écrites pour l'optimisation, et les réglages
#: existants.
DEFAULT_SEEDS = [HERE / "depart", *(DATA_DIR / "reglages" / f"{name}.toml"
                                    for name in ("defaut", "essai-c15", "variante-ben01"))]
#: Les réglages que le cadre fixe lui-même, et que le générateur ne voit pas
#: (conception 9.2, Benjamin, 2 décembre) : la forme de la question, tranchée
#: (tous les bons candidats sont en « question ») ; le tirage — température
#: 1, Gemma étant déjà très déterministe, top-k et top-p conseillés pour
#: Gemma — et les tokens par morceau (ceux de data/reglages/defaut.toml), des
#: réglages techniques dont l'effet ne ressort pas du bruit des parties.
FIXED = {
    "question": {"forme": "question"},
    "tirage": {"temperature": 1.0, "top_k": 64, "top_p": 0.95},
    "generation": {"tokens_par_segment": 16, "tokens_par_pensee": 16},
}
#: Les nouveaux essais, avec le pilote des serveurs, après une panne.
RETRIES = 3
#: Les tokens les plus probables demandés à chaque évaluation, pour la
#: visionneuse (conception 8).
TOP_LOGPROBS = 20


def parse_games(text: str) -> list[GameSpec]:
    """Les parties de `--parties` : « scénario:Joueur+Joueur,… »."""
    games = []
    for item in filter(None, (part.strip() for part in text.split(","))):
        scenario, _, players = item.partition(":")
        path = (DATA_DIR / "scenarios" / f"{scenario.strip()}.md").resolve()
        if not path.is_file():
            raise ValueError(f"scénario inconnu : {scenario.strip()}")
        games.append(GameSpec(path, tuple(p.strip() for p in players.split("+") if p.strip())))
    return games


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--dossier", required=True, help="le dossier de l'optimisation")
    parser.add_argument("--generations", type=int, default=2,
                        help="la dernière génération à mener (0 : les seuls départs)")
    parser.add_argument("--fiche", default=str(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml"))
    parser.add_argument("--parties", default=DEFAULT_GAMES,
                        help="les parties, séparées par des virgules : un scénario de "
                             "data/scenarios/, deux-points, ses joueurs séparés par des +")
    parser.add_argument("--duree", type=float, default=150.0,
                        help="secondes de jeu par partie")
    parser.add_argument("--facteur", type=float, default=1.0,
                        help="borne en temps réel d'une partie, en multiple de sa durée")
    parser.add_argument("--candidats", type=int, default=6, help="candidats par génération")
    parser.add_argument("--meilleurs", type=int, default=6,
                        help="meilleurs candidats montrés au générateur")
    parser.add_argument("--contraste", type=int, default=1,
                        help="candidats mal classés montrés au générateur, pour contraste")
    parser.add_argument("--series", type=int, default=3,
                        help="séries de parties au plus d'un meilleur candidat, rejouées "
                             "une par génération")
    parser.add_argument("--juge", default=None,
                        help="la fiche du modèle qui juge, s'il n'est pas celui qui joue "
                             "(data/modeles/…) ; il faut alors --serveurs")
    parser.add_argument("--serveurs", default=None,
                        help="les serveurs que l'optimiseur lance lui-même, un par modèle "
                             "(exps/optimisation/serveurs.toml) : il passe de l'un à l'autre")
    parser.add_argument("--tout-libre", action="store_true",
                        help="laisser tous les réglages au générateur (sinon la forme de la "
                             "question, le tirage et les tokens par morceau sont fixés)")
    parser.add_argument("--sans-telemetrie", action="store_true",
                        help="sans la télémétrie de la carte et du serveur (dans "
                             "<dossier>/telemetrie/)")
    parser.add_argument("--rapports", type=int, default=10,
                        help="rapports du juge par partie, dont il moyenne les notes")
    parser.add_argument("--carnet", default=None,
                        help="le carnet d'enseignements d'une optimisation neuve : un fichier "
                             "carnet.md, celui d'une autre optimisation par exemple")
    parser.add_argument("--depart", nargs="+", default=[str(p) for p in DEFAULT_SEEDS],
                        help="les candidats de départ : fichiers de réglages, dossiers de "
                             "candidats, ou dossiers qui en contiennent")
    args = parser.parse_args()

    folder = Path(args.dossier).resolve()
    try:
        config = Config(str(Path(args.fiche).resolve()), parse_games(args.parties), args.duree,
                        args.facteur, args.candidats, args.meilleurs, args.contraste,
                        args.series, args.rapports,
                        str(Path(args.juge).resolve()) if args.juge else None,
                        {} if args.tout_libre else FIXED)
    except ValueError as error:
        sys.exit(f"--parties : {error}")
    def make_service() -> SGLangService:
        return SGLangService(args.url, priority=True, top_logprobs=TOP_LOGPROBS)
    stored = (folder / "config.json").exists()
    servers = None
    if args.serveurs:
        servers = Servers(load_servers(Path(args.serveurs)), make_service)
    service = make_service() if servers is None else servers.service
    try:
        run = Optimisation.open(folder, service, None if stored else config, servers=servers)
    except ValueError as error:
        sys.exit(str(error))
    if stored and config.to_json() != run.config.to_json():
        print("attention : optimisation existante, son cadre enregistré est gardé")
    if servers is not None:
        servers.log = run.log
        unknown = {s.model for s in (run.sheet, run.judge_sheet)} - set(servers.specs)
        if unknown:
            sys.exit(f"{args.serveurs} : pas de serveur pour {sorted(unknown)}")
        model = servers.served() or "aucun serveur pour l'instant"
    else:
        model = service.server_info().get("model_path", "?")
        if run.judge_sheet.model != run.sheet.model:
            sys.exit(f"le juge ({run.judge_sheet.model}) n'est pas le modèle qui joue "
                     f"({run.sheet.model}) : il faut --serveurs")
        if model != run.sheet.model:
            print(f"attention : le serveur sert {model}, la fiche décrit {run.sheet.model}")
    seeds = seed_paths([Path(p) for p in args.depart])
    if args.carnet and not (folder / "carnet.md").exists():
        (folder / "carnet.md").write_text(Path(args.carnet).read_text(encoding="utf-8"),
                                          encoding="utf-8")
        run.log(f"carnet repris de {args.carnet}")
    warnings_to_file(folder / "avertissements.log")
    telemetry = None
    if not args.sans_telemetrie:
        place = folder / "telemetrie" / datetime.now().strftime("%Y%m%d-%H%M%S")
        telemetry = Telemetry(place, note=lambda text: run.log(f"télémétrie : {text}"))
        telemetry.start()
        run.log(f"télémétrie dans {place.relative_to(folder)}")
    run.log(f"optimisation {folder.name} : jusqu'à la génération {args.generations}, "
            f"{len(seeds)} départs, serveur {model}")
    try:
        # avec le pilote, un serveur mort en pleine nuit est relancé : la
        # reprise sait où l'on en était (conception 9.7)
        for attempt in range(1 + (RETRIES if servers is not None else 0)):
            if attempt:
                run.log(f"nouvel essai ({attempt}/{RETRIES}) après une panne")
            try:
                if run.run(args.generations, seeds):
                    break
            except RuntimeError as error:  # un serveur qui ne démarre pas
                run.log(f"serveurs : {error}")
            if servers is not None:
                servers.stop()
    except KeyboardInterrupt:
        run.log("interrompue : relancer la même commande pour reprendre")
    finally:
        if telemetry is not None:
            telemetry.stop()


if __name__ == "__main__":
    main()
