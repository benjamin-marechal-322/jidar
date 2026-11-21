"""Relais d'expériences : exécute les expériences déposées par Claude dans `exps/jobs/`.

Claude ne peut pas joindre le serveur d'inférence depuis sa session ; il peut en revanche
lire et écrire dans le dossier du projet. Ce relais, lancé par Benjamin à côté du
serveur, fait le lien :

- Claude dépose un fichier `exps/jobs/<nom>.json` :
  `{"script": "qualite_jeu/qualite.py", "args": ["--points", "T2"]}`, avec en option
  `"delai": 600` (secondes au-delà desquelles l'expérience est arrêtée) ;
- le relais exécute `python exps/<script> <args>` depuis la racine du dépôt, écrit la
  sortie dans `exps/jobs/<nom>.log` au fil de l'eau (sortie sans tampon), puis
  `exps/jobs/<nom>.done` (code de retour, heures, et `"delai_depasse": true` si
  l'expérience a été arrêtée) ;
- il met à jour `exps/jobs/relai.alive` toutes les quelques secondes, avec
  l'expérience en cours s'il y en a une, pour que Claude sache qu'il tourne et ce
  qu'il fait.

Seuls des scripts Python situés dans `exps/` sont exécutés. Arrêt : Ctrl+C.

Usage : `python exps/relai.py`.
"""

import json
import os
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


def heartbeat(doing: str = "") -> None:
    """Signale que le relais tourne, et ce qu'il fait."""
    text = datetime.now().isoformat() + (f" {doing}" if doing else "")
    (JOBS / "relai.alive").write_text(text, encoding="utf-8")


def run(job: Path) -> None:
    spec = json.loads(job.read_text(encoding="utf-8"))
    script = (EXPS / spec["script"]).resolve()
    if EXPS not in script.parents or script.suffix != ".py" or not script.is_file():
        raise ValueError(f"script refusé : {spec['script']}")
    args = [str(a) for a in spec.get("args", [])]
    limit = spec.get("delai")
    started = datetime.now()
    print(f"[{started:%H:%M:%S}] {job.stem} : {spec['script']} {' '.join(args)}", flush=True)
    timed_out = False
    with job.with_suffix(".log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, str(script), *args], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        while process.poll() is None:
            heartbeat(f"en cours : {job.stem} depuis {started:%H:%M:%S}")
            if limit is not None and (datetime.now() - started).total_seconds() > limit:
                process.kill()
                process.wait()
                timed_out = True
                break
            time.sleep(1)
    ended = datetime.now()
    record = {"code": process.returncode, "start": started.isoformat(), "end": ended.isoformat()}
    if timed_out:
        record["delai_depasse"] = True
    job.with_suffix(".done").write_text(json.dumps(record), encoding="utf-8")
    heartbeat()
    print(f"[{ended:%H:%M:%S}] {job.stem} : terminé (code {process.returncode}"
          + (", délai dépassé" if timed_out else "") + ")", flush=True)


def main() -> None:
    JOBS.mkdir(exist_ok=True)
    print(f"Relais en attente d'expériences dans {JOBS} (Ctrl+C pour arrêter).", flush=True)
    while True:
        heartbeat()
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
