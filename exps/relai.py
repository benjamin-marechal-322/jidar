"""Relais d'expériences : exécute les expériences déposées par Claude dans `exps/jobs/`.

Claude ne peut pas joindre le serveur d'inférence depuis sa session ; il peut en revanche
lire et écrire dans le dossier du projet. Ce relais, lancé par Benjamin à côté du
serveur, fait le lien :

- Claude dépose un fichier `exps/jobs/<nom>.json` :
  `{"script": "qualite_jeu/qualite.py", "args": ["--points", "T2"]}` ;
- le relais exécute `python exps/<script> <args>` depuis la racine du dépôt, écrit la
  sortie dans `exps/jobs/<nom>.log`, puis `exps/jobs/<nom>.done` (code de retour,
  heures) ;
- il met à jour `exps/jobs/relai.alive` à chaque passage, pour que Claude sache qu'il
  tourne.

Seuls des scripts Python situés dans `exps/` sont exécutés. Arrêt : Ctrl+C.

Usage : `python exps/relai.py`.
"""

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

EXPS = Path(__file__).resolve().parent
ROOT = EXPS.parent
JOBS = EXPS / "jobs"
POLL_SECONDS = 5


def pending() -> list[Path]:
    return sorted(p for p in JOBS.glob("*.json") if not p.with_suffix(".done").exists())


def run(job: Path) -> None:
    spec = json.loads(job.read_text(encoding="utf-8"))
    script = (EXPS / spec["script"]).resolve()
    if EXPS not in script.parents or script.suffix != ".py" or not script.is_file():
        raise ValueError(f"script refusé : {spec['script']}")
    args = [str(a) for a in spec.get("args", [])]
    started = datetime.now()
    print(f"[{started:%H:%M:%S}] {job.stem} : {spec['script']} {' '.join(args)}", flush=True)
    with job.with_suffix(".log").open("w", encoding="utf-8") as log:
        code = subprocess.call(
            [sys.executable, str(script), *args], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
        )
    ended = datetime.now()
    job.with_suffix(".done").write_text(
        json.dumps({"code": code, "start": started.isoformat(), "end": ended.isoformat()}),
        encoding="utf-8",
    )
    print(f"[{ended:%H:%M:%S}] {job.stem} : terminé (code {code})", flush=True)


def main() -> None:
    JOBS.mkdir(exist_ok=True)
    print(f"Relais en attente d'expériences dans {JOBS} (Ctrl+C pour arrêter).", flush=True)
    while True:
        (JOBS / "relai.alive").write_text(datetime.now().isoformat(), encoding="utf-8")
        for job in pending():
            try:
                run(job)
            except Exception as exc:  # une expérience fautive ne doit pas arrêter le relais
                job.with_suffix(".done").write_text(
                    json.dumps({"code": None, "error": str(exc)}), encoding="utf-8"
                )
                print(f"{job.stem} : erreur : {exc}", flush=True)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Relais arrêté.")
