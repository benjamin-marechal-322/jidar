"""Télémétrie de la carte et du serveur pendant une épreuve, sur l'hôte
Windows : tout ce qu'il faut pour dater un effondrement du serveur et le
confronter à l'état de la carte, sur une seule horloge (celle de l'hôte).

Hypothèse principale (30 novembre 2026) : sous Windows, quand la mémoire de
la carte déborde, le pilote place le surplus dans la mémoire partagée (la
mémoire vive) sans aucune erreur, et tout ralentit d'un facteur cent — la
signature des effondrements observés. La mémoire partagée a déjà été vue
occupée avec Qwen à `--mem-fraction-static` 0,88 (`doc/serveurs.md`).

Usage, depuis la racine du dépôt, serveur lancé :

    python exps/limites_sglang/telemetrie.py -- python exps/limites_sglang/limites.py \
        --duree 3000 --cap 20000
    python exps/limites_sglang/telemetrie.py -- uv run python \
        exps/optimisation/optimiser.py --dossier …
    python exps/limites_sglang/telemetrie.py         (jusqu'à Ctrl-C)

(une seule ligne pour PowerShell ; les « \\ » ne sont là que pour la
largeur de ce texte)

Écrit dans `resultats/telemetrie-<horodatage>/` (non commité) ce que décrit
`jidar.telemetrie` (gpu.csv, memoire.csv, docker.csv, serveur.log — qui suit
le conteneur du port quand il change, sans les lignes d'accès ni de
précalcul —, requetes.csv — ces lignes comptées par minute), et `commande.log` : la sortie de la
commande lancée, s'il y en a une. L'optimiseur n'a plus besoin d'être lancé
par ce script : il tient lui-même sa télémétrie (conception 9.7).

Une source indisponible est signalée et n'arrête pas les autres. La commande
lancée garde sa sortie à l'écran ; son code de sortie est rendu.
"""

import argparse
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from jidar.telemetrie import Telemetry, now

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "resultats"


def note(text: str) -> None:
    print(f"[télémétrie {now()[11:19]}] {text}", flush=True)


def run_command(command: list[str], folder: Path) -> int:
    """Lance la commande, sa sortie à l'écran et dans `commande.log`, chaque
    ligne horodatée dans le fichier."""
    with (folder / "commande.log").open("w", encoding="utf-8") as log:
        log.write(f"{now()} $ {subprocess.list2cmdline(command)}\n")
        # une commande Python écrit sa sortie au fil de l'eau et en UTF-8 dans le tube
        env = os.environ | {"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace", bufsize=1,
                                   env=env)
        try:
            for line in process.stdout:
                sys.stdout.write(line)
                log.write(f"{now()} {line}")
                log.flush()
        except KeyboardInterrupt:
            process.wait()
        return process.wait()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("commande", nargs=argparse.REMAINDER,
                        help="après « -- » : la commande à lancer pendant la télémétrie")
    args = parser.parse_args()
    command = args.commande[1:] if args.commande[:1] == ["--"] else args.commande

    folder = RESULTS / f"telemetrie-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    telemetry = Telemetry(folder, note=note)
    telemetry.start()
    note(f"dossier : {folder}")
    code = 0
    try:
        if command:
            code = run_command(command, folder)
            note(f"commande finie (code {code})")
        else:
            note("Ctrl-C pour arrêter")
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        note("arrêt")
    finally:
        telemetry.stop()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
