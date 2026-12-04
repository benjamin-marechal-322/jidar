"""Optimise les consignes, les profils et les réglages de jeu de la table LLM
par le modèle du serveur lui-même (conception 9) : des candidats de départ,
puis des générations de candidats écrits par le modèle au vu des meilleurs,
chacun joué sur les mêmes scénarios et jugé par le modèle.

Usage, depuis la racine du dépôt : un seul argument, le fichier des
paramètres de l'essai (Benjamin, 4 décembre), un par essai dans
`exps/optimisation/essais/`, commité :

    uv run python exps/optimisation/optimiser.py exps/optimisation/essais/essai11.toml

Le fichier (TOML) : `dossier`, seul obligatoire, et ce qui s'écarte des
défauts — voir `PARAMETERS` et `exps/optimisation/README.md`. Ses chemins
sont relatifs à la racine du dépôt. Une clé inconnue arrête tout.

Une optimisation interrompue (Ctrl-C, panne) reprend où elle en était : on
relance la même commande. Son cadre (fiche, parties, durée, effectifs) est
fixé à sa création ; `generations` peut croître d'une reprise à l'autre.
Le classement est dans `resume.md`, le journal dans `journal.txt`, les
avertissements des participants LLM (question mal comprise…) dans
`avertissements.log` plutôt qu'à la console ; chaque
partie est enregistrée, pour la visionneuse (`demos/visionneuse.html`).
"""

import sys
import tomllib
from dataclasses import dataclass, field, fields
from datetime import datetime
from pathlib import Path
from typing import Any, get_args, get_origin

from jidar.inference import SGLangService
from jidar.optimisation.boucle import Config, Optimisation, seed_paths, warnings_to_file
from jidar.optimisation.evaluation import GameSpec
from jidar.optimisation.serveurs import Servers, load_servers
from jidar.participants.llm import DATA_DIR
from jidar.telemetrie import Telemetry

HERE = Path(__file__).resolve().parent
#: La racine du dépôt : les chemins du fichier de paramètres en partent.
ROOT = HERE.parents[1]
#: Les parties de l'évaluation : un scénario et ses joueurs, des tables de
#: deux à cinq participants (conception 9.3). Chaque joueur en joue deux ou
#: trois ; les bavardes ensemble à deux, Zorro le réservé seul face à la MJ.
DEFAULT_GAMES = [
    {"scenario": "train-de-minuit", "joueurs": ["Yoko", "Zorro", "Xéna", "Walter"]},
    {"scenario": "station-thalassa", "joueurs": ["Zorro", "Xéna", "Walter"]},
    {"scenario": "pont-des-corbeaux", "joueurs": ["Yoko", "Xéna"]},
    {"scenario": "marche-aux-souvenirs", "joueurs": ["Zorro"]},
]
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


def parse_games(items: list[Any]) -> list[GameSpec]:
    """Les parties du fichier de paramètres : une table par partie, son
    scénario (un nom de data/scenarios/) et ses joueurs."""
    games = []
    for item in items:
        if not isinstance(item, dict) or set(item) != {"scenario", "joueurs"}:
            raise ValueError(f"une partie : un scénario et ses joueurs, pas {item!r}")
        path = (DATA_DIR / "scenarios" / f"{item['scenario']}.md").resolve()
        if not path.is_file():
            raise ValueError(f"scénario inconnu : {item['scenario']}")
        games.append(GameSpec(path, tuple(item["joueurs"])))
    return games


@dataclass
class Parameters:
    """Les paramètres d'un essai, lus dans son fichier (`load_parameters`).
    Les chemins y sont relatifs à la racine du dépôt."""

    #: le dossier de l'optimisation (seul paramètre obligatoire)
    dossier: str
    #: la dernière génération à mener (0 : les seuls départs)
    generations: int = 2
    #: la fiche du modèle qui joue et écrit les candidats
    fiche: str = "data/modeles/gemma-4-26b-a4b.toml"
    #: la fiche du modèle qui juge, s'il n'est pas celui qui joue (il faut
    #: alors `serveurs`)
    juge: str | None = None
    #: les serveurs que l'optimiseur lance lui-même, un par modèle : il passe
    #: de l'un à l'autre (exps/optimisation/serveurs.toml)
    serveurs: str | None = None
    #: l'adresse du serveur
    url: str = "http://localhost:30000"
    #: les parties : une table par partie, `scenario` et `joueurs`
    parties: list[Any] = field(default_factory=lambda: list(DEFAULT_GAMES))
    #: secondes de jeu par partie
    duree: float = 150.0
    #: borne en temps réel d'une partie, en multiple de sa durée
    facteur: float = 1.0
    #: candidats par génération
    candidats: int = 6
    #: meilleurs candidats montrés au générateur
    meilleurs: int = 6
    #: candidats mal classés montrés au générateur, pour contraste
    contraste: int = 1
    #: séries de parties au plus d'un meilleur candidat, rejouées une par
    #: génération
    series: int = 3
    #: rapports du juge par partie, dont il moyenne les notes
    rapports: int = 10
    #: laisser tous les réglages au générateur (sinon la forme de la
    #: question, le tirage et les tokens par morceau sont fixés : `FIXED`)
    tout_libre: bool = False
    #: la télémétrie de la carte et du serveur, dans <dossier>/telemetrie/
    telemetrie: bool = True
    #: le carnet d'enseignements d'une optimisation neuve (un carnet.md)
    carnet: str | None = None
    #: les candidats de départ : fichiers de réglages, dossiers de candidats,
    #: ou dossiers qui en contiennent
    depart: list[str] = field(default_factory=lambda: [
        str(p.relative_to(ROOT)) for p in DEFAULT_SEEDS])

    def path(self, value: str) -> Path:
        """Un chemin du fichier, depuis la racine du dépôt."""
        return (ROOT / value).resolve()


#: Les clés du fichier de paramètres et leurs types.
PARAMETERS = {f.name: f.type for f in fields(Parameters)}


def _allowed(kind: Any) -> tuple[type, ...]:
    """Les types de valeur TOML admis pour un champ de `Parameters`."""
    if kind is float:
        return (int, float)
    if get_origin(kind) is list:
        return (list,)
    if get_origin(kind) is not None:  # str | None : la clé absente vaut None
        return tuple(t for t in get_args(kind) if t is not type(None))
    return (kind,)


def load_parameters(path: Path) -> Parameters:
    """Les paramètres d'un essai, lus dans le fichier `path` ; `ValueError`
    pour une clé inconnue, manquante ou d'un mauvais type."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ValueError(f"{path} : {error}") from None
    unknown = sorted(set(data) - set(PARAMETERS))
    if unknown:
        raise ValueError(f"{path} : clés inconnues {unknown} (connues : {sorted(PARAMETERS)})")
    if "dossier" not in data:
        raise ValueError(f"{path} : il manque `dossier`")
    for key, value in data.items():
        allowed = _allowed(PARAMETERS[key])
        if not isinstance(value, allowed) or (bool not in allowed and isinstance(value, bool)):
            raise ValueError(f"{path} : `{key}` de type {PARAMETERS[key]}, pas {value!r}")
    if not all(isinstance(item, str) for item in data.get("depart", [])):
        raise ValueError(f"{path} : `depart` est une liste de chemins")
    return Parameters(**data)


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit("usage : optimiser.py <fichier de paramètres de l'essai> "
                 "(exps/optimisation/essais/…)")
    try:
        args = load_parameters(Path(sys.argv[1]))
        config = Config(str(args.path(args.fiche)), parse_games(args.parties), args.duree,
                        args.facteur, args.candidats, args.meilleurs, args.contraste,
                        args.series, args.rapports,
                        str(args.path(args.juge)) if args.juge else None,
                        {} if args.tout_libre else FIXED)
    except ValueError as error:
        sys.exit(str(error))
    folder = args.path(args.dossier)

    def make_service() -> SGLangService:
        return SGLangService(args.url, priority=True, top_logprobs=TOP_LOGPROBS)
    stored = (folder / "config.json").exists()
    servers = None
    if args.serveurs:
        servers = Servers(load_servers(args.path(args.serveurs)), make_service)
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
                     f"({run.sheet.model}) : il faut `serveurs`")
        if model != run.sheet.model:
            print(f"attention : le serveur sert {model}, la fiche décrit {run.sheet.model}")
    seeds = seed_paths([args.path(p) for p in args.depart])
    if args.carnet and not (folder / "carnet.md").exists():
        (folder / "carnet.md").write_text(args.path(args.carnet).read_text(encoding="utf-8"),
                                          encoding="utf-8")
        run.log(f"carnet repris de {args.carnet}")
    warnings_to_file(folder / "avertissements.log")
    telemetry = None
    if args.telemetrie:
        place = folder / "telemetrie" / datetime.now().strftime("%Y%m%d-%H%M%S")
        telemetry = Telemetry(place, note=lambda text: run.log(f"télémétrie : {text}"))
        telemetry.start()
        run.log(f"télémétrie dans {place.relative_to(folder)}")
    run.log(f"paramètres : {sys.argv[1]}")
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
