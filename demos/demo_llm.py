"""Des participants LLM réels (phase 4a, conception 7) : Yoko et Zorro, deux
joueurs LLM, et Alice, MJ humaine scriptée, qui ouvre la scène puis se tait.

Il faut un serveur SGLang lancé avec la fiche du modèle (par défaut Gemma 4
26B A4B, commande dans `doc/serveurs.md`, options de priorité comprises).
La démo vérifie d'abord le serveur et le gabarit de chat, puis
joue la scène :

- en temps virtuel par défaut (régime sans humain réel, `doc/service-llm.md`
  § 6) : le temps de jeu ne dépend pas de la vitesse du serveur, et la partie
  avance au plus vite (les LLM sont interrogés en parallèle) ;
- en temps réel avec `--temps-reel` : un fil par LLM, demandes concurrentes,
  priorités par échéance.

À la fin : la vue d'ensemble de la partie (`render_overview`), que nul
participant ne perçoit en entier : tous les événements et toutes les
annotations, et les pensées des LLM, dans les silences où elles ont lieu.
`--vue F` l'écrit aussi dans le fichier F, tenu à jour au fil de la partie
(toutes les 10 s de jeu en temps virtuel, à la fin en temps réel).

`--reprise F [--frontiere N]` reprend une partie enregistrée (conception
4.7) : là où elle s'était arrêtée, ou à la frontière N telle que la
visionneuse la numérote — ce qui s'y joue est rejoué. La fiche et la table
sont celles de l'enregistrement, sauf `--fiche`, ses réglages aussi s'ils sont
encore là, sauf `--reglages` ; consignes, profils et graine peuvent changer ;
`--duree` compte la suite.

`--reglages F` : les réglages de jeu (conception 7.5) — consignes, profils,
forme de la question, libellés et exposants des actions, tirage — dans un
fichier complet (`data/reglages/defaut.toml` par défaut) ; `--consignes` et
`--profils` remplacent les leurs.

`--enregistrement [F]` enregistre la partie pour la visionneuse
(`demos/visionneuse.html`, conception 8) : la vue d'ensemble, et pour
chaque LLM ses prompts et les sorties brutes du modèle, frontière par
frontière. Sans nom de fichier, dans `parties/` (hors du dépôt). Écrit comme
la vue, et aussi si la partie est interrompue.

Exécution : uv run python demos/demo_llm.py [options] (`--help` pour toutes).
Exemples, serveur lancé (`doc/serveurs.md`) :

- deux joueurs LLM face à Alice, 40 s de jeu, sur Gemma (la fiche par
  défaut) :
  `uv run python demos/demo_llm.py`
- la table entièrement LLM sur Qwen3.8 W4A16, 5 minutes, vue d'ensemble
  tenue à jour et partie enregistrée (dans `parties/`) :
  `uv run python demos/demo_llm.py --mj-llm --fiche data/modeles/qwen3.8-27b-int4.toml
  --duree 300 --vue vue.txt --enregistrement`
- la même avec la configuration d'essai du 15 novembre (série `coupures`,
  forme `question`, exposants 0,1) et d'autres profils :
  `uv run python demos/demo_llm.py --mj-llm --reglages data/reglages/essai-c15.toml
  --profils mes-profils.md --enregistrement`
- reprendre une partie enregistrée là où elle s'était arrêtée, 60 s de plus,
  en enregistrant la suite (la fiche et la table sont celles de la partie) :
  `uv run python demos/demo_llm.py --reprise parties/20261128-191500-qwen3.8-27b-int4.json.gz
  --duree 60 --enregistrement`
- rejouer un moment suspect : reprendre à la frontière 421 (le numéro de la
  visionneuse, « 421 / 717 »), avec une autre graine ou d'autres consignes :
  `uv run python demos/demo_llm.py --reprise parties/X.json.gz --frontiere 421
  --graine 7 --duree 20 --enregistrement parties/X-421-g7.json.gz`
- en temps réel, chaque décision `<agir>` tirée affichée :
  `uv run python demos/demo_llm.py --temps-reel --details`

Une partie enregistrée se revoit en ouvrant `demos/visionneuse.html` dans un
navigateur, puis en y choisissant le fichier.
"""

import argparse
import dataclasses
import json
import logging
import random
import re
import textwrap
import threading
import time
from pathlib import Path

import demo_helpers  # noqa: F401 — sortie UTF-8

from jidar.engine import Engine, EngineConfig, RealTimePilot, UniformArbitration, VirtualPilot
from jidar.inference import SGLangService
from jidar.participants import HumanScriptStep, ScriptedReactiveParticipant
from jidar.participants.llm import (
    DATA_DIR,
    DEFAULT_SETTINGS,
    LlmParticipant,
    ModelSheet,
    game_master_profile,
    profile_text,
)
from jidar.protocol import (
    Action,
    ParticipantAction,
    ParticipantMessage,
    ParticipantMessageType,
    ReactiveParticipantRelay,
)
from jidar.recording import GameRecorder, Resume, load_resume
from jidar.transcript import (
    SILENCE_TICK_DURATION,
    EndCause,
    EventType,
    Marker,
    Participant,
    ParticipantRole,
    ThoughtNote,
    render_overview,
    render_view,
    silence_ticks,
)

PEOPLE = [
    Participant("alice", "Alice", ParticipantRole.GAME_MASTER),
    Participant("yoko", "Yoko", ParticipantRole.PLAYER),
    Participant("zorro", "Zorro", ParticipantRole.PLAYER),
]

#: La table entièrement LLM (`--mj-llm`) : Vera mène le Sanglier Roux.
LLM_TABLE = [
    Participant("vera", "Vera", ParticipantRole.GAME_MASTER),
    Participant("yoko", "Yoko", ParticipantRole.PLAYER),
    Participant("zorro", "Zorro", ParticipantRole.PLAYER),
    Participant("xena", "Xéna", ParticipantRole.PLAYER),
    Participant("walter", "Walter", ParticipantRole.PLAYER),
]
SCENARIO = DATA_DIR / "scenarios" / "sanglier-roux.md"

OPENING = (
    "Bonsoir à tous, on commence. Yoko, tu joues Lyra, une barde elfe ; Zorro, tu "
    "joues Brok, un nain forgeron. Vous arrivez à la nuit tombée devant l'auberge du "
    "Sanglier Roux. La porte est fermée, une lanterne se balance au-dessus. Que "
    "faites-vous ?"
)

#: Combien des tokens les plus probables l'enregistrement garde à chaque
#: décision, en plus des numéros.
TOP_LOGPROBS = 20
#: Le dossier des enregistrements sans nom de fichier.
RECORDINGS_DIR = Path(__file__).resolve().parent.parent / "parties"

PRIORITY_FLAGS = (
    "enable_priority_scheduling",
    "disable_priority_preemption",
    "schedule_low_priority_values_first",
)


def act(kind: Action) -> ParticipantMessage:
    return ParticipantMessage(ParticipantMessageType.ACTION, ParticipantAction(kind))


def say(text: str) -> ParticipantMessage:
    return ParticipantMessage(ParticipantMessageType.LOCUTION, text)


def scripted_alice(resumed_at: Marker | None = None) -> ScriptedReactiveParticipant:
    """Alice, MJ humaine scriptée : elle ouvre la scène, puis se tait. Dans
    une partie reprise, ce qui est passé de son script ne se rejoue pas."""
    steps = [
        HumanScriptStep(Marker(0, 4), act(Action.TAKE_FLOOR)),
        HumanScriptStep(Marker(0, 4), say(OPENING)),
        HumanScriptStep(Marker(1, 2), act(Action.STOP_SPEAKING)),
    ]
    if resumed_at is not None:
        # une étape agit à la frontière de son marqueur : à celle de la
        # reprise, elle est rejouée
        steps = [step for step in steps if step.at >= resumed_at]
    return ScriptedReactiveParticipant(ReactiveParticipantRelay(), "alice", PEOPLE, steps)


def load_resume_arguments(args) -> Resume | None:
    """La reprise demandée (`--reprise`, `--frontiere`) ; elle donne la fiche
    (sauf `--fiche`) et la table de la partie."""
    if not args.reprise:
        if args.frontiere is not None:
            raise SystemExit("--frontiere va avec --reprise")
        return None
    frontier = None if args.frontiere is None else args.frontiere - 1
    resume = load_resume(args.reprise, frontier)
    meta = resume.data["meta"]
    if args.fiche is None and meta.get("fiche"):
        args.fiche = str(DATA_DIR / "modeles" / meta["fiche"])
    if args.reglages is None and Path(meta.get("reglages_fichier", "")).is_file():
        args.reglages = meta["reglages_fichier"]
    table_llm = meta.get("table") == "llm"
    if args.mj_llm and not table_llm:
        print("  attention : la partie reprise a Alice pour MJ, --mj-llm est ignoré")
    args.mj_llm = table_llm
    marker = resume.marker
    last = resume.past.event(len(resume.past) - 1)
    if not table_llm and last.type is EventType.LOCUTION and last.speaker == "alice":
        # son script envoie sa réplique d'un coup : elle ne la reprendrait pas
        raise SystemExit("reprise impossible pendant la réplique scriptée d'Alice : choisir "
                         "une frontière avant sa prise de parole ou après sa réplique")
    print(f"Reprise de {args.reprise}, frontière {resume.frontier + 1} / "
          f"{len(resume.data['frontiers'])} (événement {marker.event_index}, frontière "
          f"{marker.boundary}), table {'LLM' if args.mj_llm else 'avec Alice'}", flush=True)
    return resume


def resumed_past(args, people: list[Participant], llms: dict):
    """Le passé de la partie reprise, s'il y en a une : ses participants sont
    ceux de la table, et les LLM retrouvent leurs pensées."""
    if args.resume is None:
        return None
    if args.resume.past.participants != {p.id: p for p in people}:
        raise SystemExit("la partie reprise n'a pas les participants de cette table")
    for pid, participant in llms.items():
        participant.restore_thoughts(args.resume.thoughts.get(pid, []))
    return args.resume.past


def check_server(service: SGLangService, sheet: ModelSheet) -> None:
    info = service.server_info()
    model = info.get("model_path", "?")
    print(f"Serveur : {model}")
    if model != sheet.model:
        print(f"  attention : la fiche décrit {sheet.model}")
    missing = [flag for flag in PRIORITY_FLAGS if not info.get(flag)]
    if missing:
        print(f"  attention : options absentes ({', '.join(missing)}) : priorités inopérantes")
    skeleton = service.chat_skeleton(sheet.template_options, sheet.end_token, sheet.reply_suffix)
    print(f"Gabarit découvert : {skeleton}")
    server, pieces = service.check_skeleton(sheet.template_options, sheet.end_token,
                                            reply_suffix=sheet.reply_suffix)
    if server != pieces:
        print("  attention : l'assemblage par morceaux diffère du rendu du serveur :")
        print(f"    serveur  {server}\n    morceaux {pieces}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--fiche", default=None,
                        help="fiche du modèle (sinon celle de la reprise, ou Gemma 4 26B A4B)")
    parser.add_argument("--duree", type=float, default=40.0, help="secondes de jeu")
    parser.add_argument("--graine", type=int, default=1)
    parser.add_argument("--temps-reel", action="store_true")
    parser.add_argument("--details", action="store_true", help="chaque décision tirée")
    parser.add_argument("--mj-llm", action="store_true",
                        help="table entièrement LLM : Vera (MJ), Yoko, Zorro, Xéna, Walter, "
                             "sur le scénario du Sanglier Roux")
    parser.add_argument("--reglages", default=None,
                        help="réglages de jeu (sinon ceux de la reprise, ou "
                             "data/reglages/defaut.toml)")
    parser.add_argument("--consignes", default="",
                        help="fichier de consignes (sinon celui des réglages)")
    parser.add_argument("--profils", default="",
                        help="fichier des profils (sinon celui des réglages)")
    parser.add_argument("--journal", default="",
                        help="table LLM : fichier JSONL où écrire chaque prompt de génération")
    parser.add_argument("--journal-agir", default="",
                        help="table LLM : identifiants (séparés par des virgules) dont les "
                             "décisions <agir> vont aussi au journal")
    parser.add_argument("--vue", default="",
                        help="fichier où écrire la vue d'ensemble, tenu à jour au fil de la partie")
    parser.add_argument("--enregistrement", nargs="?", const="auto", default="",
                        help="fichier où enregistrer la partie pour la visionneuse (sans nom : "
                             "dans parties/)")
    parser.add_argument("--reprise", default="",
                        help="enregistrement d'une partie à reprendre")
    parser.add_argument("--frontiere", type=int, default=None,
                        help="avec --reprise : la frontière de reprise, numérotée comme dans "
                             "la visionneuse (sinon la dernière)")
    parser.add_argument("--prompt", action="store_true",
                        help="affiche à la fin le prompt <parler> de Yoko")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.details else logging.WARNING,
                        format="%(message)s")
    logging.getLogger("jidar.engine").setLevel(logging.WARNING)

    args.resume = load_resume_arguments(args)
    if args.fiche is None:
        args.fiche = str(DATA_DIR / "modeles" / "gemma-4-26b-a4b.toml")
    if args.reglages is None:
        args.reglages = str(DEFAULT_SETTINGS)
    sheet = ModelSheet.load(args.fiche, args.reglages)
    if args.consignes:
        sheet = dataclasses.replace(sheet, consignes=Path(args.consignes).resolve())
    if args.profils:
        sheet = dataclasses.replace(sheet, profiles=Path(args.profils).resolve())
    service = SGLangService(args.url, priority=True,
                            top_logprobs=TOP_LOGPROBS if args.enregistrement else 0)
    check_server(service, sheet)
    if args.enregistrement == "auto":
        RECORDINGS_DIR.mkdir(exist_ok=True)
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-{Path(args.fiche).stem}.json.gz"
        args.enregistrement = str(RECORDINGS_DIR / name)

    rng = random.Random(args.graine)
    if args.mj_llm:
        play_llm_table(args, service, sheet, rng)
        return
    llms = {
        pid: LlmParticipant(pid, PEOPLE, service, sheet,
                            profile_text(name, sheet.profiles),
                            rng=random.Random(rng.random()))
        for pid, name in (("yoko", "Yoko"), ("zorro", "Zorro"))
    }
    alice = scripted_alice(args.resume.marker if args.resume else None)
    engine = Engine(
        PEOPLE,
        reactive_ids=["alice"],
        speculative_ids=list(llms),
        config=EngineConfig(silence_block=10, lot_size=5),
        arbitration=UniformArbitration(args.graine),
        past=resumed_past(args, PEOPLE, llms),
        present=args.resume.marker if args.resume else None,
    )
    recorder = make_recorder(args, engine, service, sheet, llms)
    speculative = recorder.wrap() if recorder else llms

    started = time.monotonic()
    try:
        if args.temps_reel:
            pilot = RealTimePilot(engine, relays={"alice": alice.relay}, speculative=speculative)
            stop = threading.Event()
            pump = threading.Thread(target=alice.run, args=(stop,))
            pump.start()
            try:
                pilot.run(args.duree)
            finally:
                stop.set()
                pump.join()
        else:
            pilot = VirtualPilot(engine, reactive={"alice": alice}, speculative=speculative,
                                 parallel=True)
            step = 10.0
            until = step
            while until <= args.duree:
                pilot.run(until=until)
                print(f"… {until:.0f} s de jeu, {time.monotonic() - started:.0f} s écoulées",
                      flush=True)
                write_overview(args.vue, engine, llms, until)
                save_recording(args, recorder)
                until += step
    finally:
        save_recording(args, recorder, last=True)
    elapsed = time.monotonic() - started

    print(f"\n=== La partie, vue d'ensemble ({elapsed:.0f} s écoulées) ===\n")
    print_overview(engine, llms)
    write_overview(args.vue, engine, llms, args.duree)

    if args.prompt:
        print("\n=== Prompt <parler> de Yoko, tel qu'envoyé ===\n")
        print(service.detokenize(llms["yoko"].speech_prompt()))


def make_recorder(args, engine: Engine, service: SGLangService, sheet: ModelSheet,
                  llms: dict) -> GameRecorder | None:
    """L'enregistrement de la partie, si demandé (`--enregistrement`)."""
    if not args.enregistrement:
        return None
    meta = {
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
        "modele": sheet.model,
        "fiche": Path(args.fiche).name,
        "consignes": Path(sheet.consignes).name,
        "profils": Path(sheet.profiles).name,
        "graine": args.graine,
        "duree": args.duree,
        "temps_reel": args.temps_reel,
        "table": "llm" if args.mj_llm else "alice",
        # les réglages en entier, textes compris : la partie dit avec quoi elle
        # a été jouée
        "reglages_fichier": str(Path(args.reglages).resolve()),
        "reglages": sheet.game_settings(),
        "textes": {"consignes": sheet.consignes.read_text(encoding="utf-8"),
                   "profils": sheet.profiles.read_text(encoding="utf-8")},
    }
    if args.resume is not None:
        meta["reprise"] = {"de": Path(args.reprise).name, "frontiere": args.resume.frontier + 1}
    return GameRecorder(engine, service, llms, meta, args.resume)


def save_recording(args, recorder: GameRecorder | None, last: bool = False) -> None:
    """Écrit l'enregistrement ; à la fin (`last`), arrête son fil et dit où il
    est."""
    if recorder is None:
        return
    if not last:
        try:
            recorder.write(args.enregistrement)
        except OSError as error:  # le fichier ouvert ailleurs : la partie continue
            print(f"Enregistrement impossible pour l'instant : {error!r}", flush=True)
        return
    try:  # à la fin, ou sur une erreur de la partie : ne pas la masquer
        recorder.write(args.enregistrement)
        print(f"Partie enregistrée : {args.enregistrement}", flush=True)
    except Exception as error:
        print(f"Enregistrement impossible : {error!r}", flush=True)
    finally:
        recorder.close()


class CountingService:
    """Le service, avec le compte et la durée cumulée de ses appels (avancement)."""

    def __init__(self, inner: SGLangService):
        self._inner = inner
        self.counts = {"score": 0, "generate": 0}
        self.seconds = {"score": 0.0, "generate": 0.0}
        self.branches = 0

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def _timed(self, kind, call):
        start = time.monotonic()
        try:
            return call()
        finally:
            self.counts[kind] += 1
            self.seconds[kind] += time.monotonic() - start

    def score(self, context, branches, *rest):
        self.branches += len(branches)
        return self._timed("score", lambda: self._inner.score(context, branches, *rest))

    def generate(self, *args):
        return self._timed("generate", lambda: self._inner.generate(*args))


class JournalService:
    """Le service vu par un participant, qui écrit chaque génération dans un
    journal JSONL : le prompt tel qu'envoyé (tokens rendus en texte par le
    serveur), le texte produit et la fin de tour."""

    def __init__(self, inner, participant_id: str, journal, lock: threading.Lock):
        self._inner = inner
        self._participant_id = participant_id
        self._journal = journal
        self._lock = lock

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def generate(self, context, suffix, max_tokens, sampling, constraint, deadline, token):
        out = self._inner.generate(context, suffix, max_tokens, sampling, constraint, deadline,
                                   token)
        record = {
            "participant": self._participant_id,
            "deadline": deadline,
            "max_tokens": max_tokens,
            "prompt": self._inner.detokenize([*context.tokens, *suffix]),
            "text": out.text,
            "end_of_turn": out.end_of_turn,
        }
        with self._lock:
            self._journal.write(json.dumps(record, ensure_ascii=False) + "\n")
            self._journal.flush()
        return out


#: Les tokens de fin de prompt rendus pour chaque décision journalisée.
DECISION_TAIL_TOKENS = 250


def decision_writer(service, journal, lock: threading.Lock):
    """Écrit une décision `<agir>` au journal : la fin du prompt, et le prompt
    entier quand la décision n'est pas « ne rien faire » ou qu'elle était
    probable (p brute de « rien » sous 0,5)."""
    def write(record: dict) -> None:
        prompt = record.pop("prompt")
        record = {"kind": "agir", **record}
        if record["action"] != "rien" or record["raw"].get("rien", 0.0) < 0.5:
            record["prompt"] = service.detokenize(prompt)
        else:
            record["tail"] = service.detokenize(prompt[-DECISION_TAIL_TOKENS:])
        with lock:
            journal.write(json.dumps(record, ensure_ascii=False) + "\n")
            journal.flush()
    return write


def progress(engine: Engine, llms: dict, service: "CountingService") -> str:
    """Une ligne d'avancement : événements, coupures, pensées, appels au serveur,
    et la dernière ligne du transcript."""
    transcript = engine.transcript
    cuts = sum(1 for e in transcript.events if e.end is not None
               and e.end.cause is EndCause.TAKE_FLOOR and e.type is EventType.LOCUTION)
    thinking = sum(1 for p in llms.values() for t in p.thoughts if not t.closed)
    last = render_view(llms["vera"].replica, "vera").rsplit("\n", 1)[-1][-90:]
    calls = ", ".join(f"{k} {service.counts[k]} ({service.seconds[k]:.0f} s)"
                      for k in service.counts)
    return (f"{len(transcript)} événements, {cuts} coupures, {thinking} pensées ouvertes ; "
            f"appels : {calls}, {service.branches} fins\n    dernière ligne : {last}")


def thought_notes(llms: dict) -> dict[int, list[ThoughtNote]]:
    """Les pensées des LLM, pour la vue d'ensemble, par index du silence où
    elles ont lieu (la copie d'un participant a les index du transcript,
    conception 2.7), tick par tick."""
    notes: dict[int, list[ThoughtNote]] = {}
    for pid, participant in llms.items():
        for thought in participant.thoughts:
            notes.setdefault(thought.event_index, []).append(
                ThoughtNote(pid, thought.start, tuple(participant.thought_ticks(thought)),
                            thought.closed)
            )
    return notes


#: Les balises courtes (silences, gestes), que le retour à la ligne ne coupe pas.
SHORT_TAG = re.compile(r"\[[^\[\]]{1,40}\]")


def overview_lines(engine: Engine, llms: dict) -> list[str]:
    """La vue d'ensemble de la partie, pensées comprises, repliée à 100
    colonnes sans couper une balise courte."""
    lines = []
    for line in render_overview(engine.transcript, thoughts=thought_notes(llms)).split("\n"):
        indent = line[: len(line) - len(line.lstrip(" "))]
        kept = SHORT_TAG.sub(lambda m: m.group().replace(" ", "\0"), line)
        lines.append(
            textwrap.fill(kept, 100, subsequent_indent=indent + "    ").replace("\0", " ")
        )
    return lines


def print_overview(engine: Engine, llms: dict) -> None:
    for line in overview_lines(engine, llms):
        print(line)


def write_overview(path: str, engine: Engine, llms: dict, game_seconds: float) -> None:
    """Écrit la vue d'ensemble dans `path` (rien sans fichier), en entier à
    chaque appel : écrite à côté puis renommée, le fichier est toujours
    complet pour qui le lit pendant la partie."""
    if not path:
        return
    target = Path(path)
    staging = target.with_name(target.name + ".tmp")
    header = f"Vue d'ensemble à {game_seconds:.0f} s de jeu ({time.strftime('%H:%M:%S')})\n\n"
    staging.write_text(header + "\n".join(overview_lines(engine, llms)) + "\n", encoding="utf-8")
    staging.replace(target)


def play_llm_table(args, service: SGLangService, sheet: ModelSheet, rng: random.Random) -> None:
    """La table entièrement LLM, en temps virtuel (régime sans humain) ou réel."""
    base = service
    service = CountingService(service)
    journal = open(args.journal, "w", encoding="utf-8") if args.journal else None
    lock = threading.Lock()
    llms = {}
    for person in LLM_TABLE:
        if person.role is ParticipantRole.GAME_MASTER:
            profile = game_master_profile(person.name, SCENARIO, sheet.profiles)
        else:
            profile = profile_text(person.name, sheet.profiles)
        seen = JournalService(service, person.id, journal, lock) if journal else service
        llms[person.id] = LlmParticipant(person.id, LLM_TABLE, seen, sheet, profile,
                                         rng=random.Random(rng.random()))
        if journal and person.id in args.journal_agir.split(","):
            llms[person.id].decision_journal = decision_writer(service, journal, lock)
    engine = Engine(
        LLM_TABLE,
        reactive_ids=[],
        speculative_ids=list(llms),
        config=EngineConfig(silence_block=10, lot_size=5),
        arbitration=UniformArbitration(args.graine),
        past=resumed_past(args, LLM_TABLE, llms),
        present=args.resume.marker if args.resume else None,
    )
    recorder = make_recorder(args, engine, base, sheet, llms)
    speculative = recorder.wrap() if recorder else llms
    started = time.monotonic()
    try:
        if args.temps_reel:
            RealTimePilot(engine, speculative=speculative).run(args.duree)
        else:
            pilot = VirtualPilot(engine, speculative=speculative, parallel=True)
            until = 10.0
            while until <= args.duree:
                pilot.run(until=until)
                print(f"… {until:.0f} s de jeu, {time.monotonic() - started:.0f} s écoulées : "
                      f"{progress(engine, llms, service)}", flush=True)
                write_overview(args.vue, engine, llms, until)
                save_recording(args, recorder)
                until += 10.0
    finally:
        save_recording(args, recorder, last=True)
    print(f"\n=== La partie ({time.monotonic() - started:.0f} s écoulées) ===\n")
    events = engine.transcript.events
    silences = sorted(silence_ticks(e.duration_ticks) * SILENCE_TICK_DURATION for e in events
                      if e.type is EventType.SILENCE)
    cuts = sum(1 for e in events if e.type is EventType.LOCUTION and e.end is not None
               and e.end.cause is EndCause.TAKE_FLOOR)
    if silences:
        print(f"{sum(1 for e in events if e.type is EventType.LOCUTION)} locutions, {cuts} "
              f"coupures ; {len(silences)} silences, médiane "
              f"{silences[len(silences) // 2]:.1f} s, {sum(1 for x in silences if x < 0.5)} "
              f"de moins de 0,5 s")
    present = engine.transcript.present
    print(f"(présent : événement {present.event_index}, frontière {present.boundary})\n")
    print_overview(engine, llms)
    write_overview(args.vue, engine, llms, args.duree)


if __name__ == "__main__":
    main()
