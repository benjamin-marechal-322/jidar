"""Relais d'expériences : exécute les expériences déposées par Claude dans `exps/jobs/`.

Claude ne peut pas joindre le serveur d'inférence depuis sa session ; il peut en revanche
lire et écrire dans le dossier du projet. Ce relais, lancé par Benjamin à côté du
serveur, fait le lien :

- Claude dépose un fichier `exps/jobs/<nom>.json` (écrit à côté puis renommé, pour
  que le relais ne le lise jamais à moitié) :
  `{"script": "qualite_jeu/qualite.py", "args": ["--points", "T2"]}`, avec en option
  `"delai": 600` (secondes au-delà desquelles l'expérience est arrêtée) ;
- le relais exécute `python exps/<script> <args>` depuis la racine du dépôt, écrit la
  sortie dans `exps/jobs/<nom>.log` au fil de l'eau (sortie sans tampon, en UTF-8 :
  sous Windows, une sortie redirigée serait sinon en cp1252, qui ne sait pas écrire
  l'espace fine insécable), puis
  `exps/jobs/<nom>.done` (code de retour, heures, et `"delai_depasse": true` si
  l'expérience a été arrêtée) ;
- il met à jour `exps/jobs/relai.alive` toutes les quelques secondes, avec
  l'expérience en cours s'il y en a une, pour que Claude sache qu'il tourne et ce
  qu'il fait.

Seuls des scripts Python situés dans `exps/` sont exécutés, sauf le relais lui-même ;
un travail mal formé (script refusé, arguments qui ne sont pas une liste de chaînes,
délai qui n'est pas un nombre positif) est refusé avant tout lancement. Un fichier
illisible récent est laissé pour le passage suivant (il s'écrit peut-être encore).
Arrêt : Ctrl+C, qui arrête aussi l'expérience en cours ; elle sera relancée au
redémarrage du relais.

Usage : `python exps/relai.py`.
"""

import json
import math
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
#: Un travail illisible plus récent que cela s'écrit peut-être encore.
FRESH_SECONDS = 10


def pending() -> list[Path]:
    return sorted(p for p in JOBS.glob("*.json") if not p.with_suffix(".done").exists())


def heartbeat(doing: str = "") -> None:
    """Signale que le relais tourne, et ce qu'il fait."""
    text = datetime.now().isoformat() + (f" {doing}" if doing else "")
    (JOBS / "relai.alive").write_text(text, encoding="utf-8")


def check(spec: dict) -> tuple[Path, list[str], float | None]:
    """Le script, les arguments et le délai d'un travail ; `ValueError` si le
    travail est mal formé."""
    script = (EXPS / str(spec.get("script"))).resolve()
    if (
        EXPS not in script.parents
        or script.suffix != ".py"
        or not script.is_file()
        or script == Path(__file__).resolve()
    ):
        raise ValueError(f"script refusé : {spec.get('script')}")
    args = spec.get("args", [])
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise ValueError(f"arguments : une liste de chaînes attendue : {args!r}")
    limit = spec.get("delai")
    if limit is not None and not (
        isinstance(limit, (int, float)) and not isinstance(limit, bool)
        and math.isfinite(limit) and limit > 0
    ):
        raise ValueError(f"délai : un nombre de secondes positif attendu : {limit!r}")
    return script, args, limit


def run(job: Path) -> None:
    spec = json.loads(job.read_text(encoding="utf-8"))
    if not isinstance(spec, dict):
        raise ValueError(f"travail : un objet JSON attendu : {spec!r}")
    script, args, limit = check(spec)
    started = datetime.now()
    print(f"[{started:%H:%M:%S}] {job.stem} : {spec['script']} {' '.join(args)}", flush=True)
    timed_out = False
    with job.with_suffix(".log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, str(script), *args], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
        )
        try:
            while process.poll() is None:
                heartbeat(f"en cours : {job.stem} depuis {started:%H:%M:%S}")
                if limit is not None and (datetime.now() - started).total_seconds() > limit:
                    timed_out = True
                    break
                time.sleep(1)
        finally:  # délai dépassé, Ctrl+C ou erreur du relais : l'expérience s'arrête
            if process.poll() is None:
                process.kill()
                process.wait()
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
            except json.JSONDecodeError:
                if time.time() - job.stat().st_mtime < FRESH_SECONDS:
                    continue  # en cours d'écriture : au passage suivant
                job.with_suffix(".done").write_text(
                    json.dumps({"code": None, "error": "JSON illisible"}), encoding="utf-8"
                )
                print(f"{job.stem} : erreur : JSON illisible", flush=True)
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
