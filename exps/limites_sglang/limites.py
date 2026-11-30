"""Mesure la tenue d'un serveur SGLang face à la charge soutenue d'une vraie partie
(les essais d'optimisation 1 à 3 : le serveur meurt au bout de deux minutes de jeu).

Le scénario reproduit la charge réelle d'une table LLM jouée en parallèle
(`play_table` + `GameRecorder`, conception 9) :

- cinq participants, chacun avec son propre contexte (le transcript entier), qui
  croît au fil de la partie ;
- par tour, une requête groupée par participant : cinq branches ne différant que
  par leur fin (un lot, spec III.2), probabilités des numéros pour le premier
  token (`token_ids_logprob`), `top_logprobs_num` 20, priorité croissante ;
- de courtes générations contrainte par expression régulière (16 tokens, le jeu
  de caractères de la fiche) : les générations de parole et de pensée
  (spec III.1, III.4) — la part de la charge qu'aucun banc d'essai n'avait
  testée (`exps/sglang_lot/` n'emploie pas de contrainte) ;
- un fil d'arrière-plan de détokenisations, comme l'enregistrement de la partie
  (`recording.py`) : des détokenisations courantes fréquentes, et de loin en
  loin la détokenisation du prompt entier ;
- de loin en loin un appel long et libre comme le juge de partie (conception 9) :
  une génération sans contrainte jusqu'à 3 000 tokens sur la fin d'un
  contexte, toutes les `--juge` secondes (300 par défaut, 0 pour le couper),
  en solo — les participants s'arrêtent pendant l'appel, comme dans le jeu où
  le juge tourne entre deux parties, sans requête concurrente (conception 7.2).

Le script tourne jusqu'à `--duree` secondes, ou jusqu'à ce que le serveur
meure (connexions refusées ou coupées, ou des pannes persistantes de toute
autre nature) : il note alors l'instant de la mort, l'état de la charge (tour,
taille des contextes, requêtes en vol), et sort avec le code 1. S'il survit,
code 0. Toutes les dix secondes, la console donne la latence de la fenêtre
précédente (min, médiane, pire) — une dégradation se voit avant la mort. Les
latences par phase (médiane / pire cas) et les pannes sont écrites dans
`resultats/` (non commité).

Usage (serveur lancé, voir doc/serveurs.md) :

    python exps/limites_sglang/limites.py --url http://localhost:30000
    python exps/limites_sglang/limites.py --duree 600 --contexte 3000 --croissance 70

Le script n'utilise que la bibliothèque standard.
"""

from __future__ import annotations

import argparse
import http.client
import itertools
import json
import random
import statistics
import threading
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULTS = HERE / "resultats"
#: Au plafond, la fin du contexte qui change d'un tour à l'autre, en tokens.
TAIL_CHURN = 1000

#: La même échelle de priorités que le jeu : `event_index * 2**24 + frontière`.
PRIORITY_START = 1 << 24
PRIORITY_STEP = 1

#: Les phrases du contexte synthétique : du texte français plausiblement long.
_PHRASES = [
    "Le train part dans une demi-heure et la gare est presque vide.",
    "Vera ouvre la porte du wagon de tête et laisse entrer le vent froid.",
    "Yoko compte les passagers un par un, sans lever les yeux de sa liste.",
    "Zorro s'accroche à la rampe près de la porte et regarde défiler le quai.",
    "Xéna demande au contrôleur si le prochain arrêt est réellement desservi.",
    "Walter allume une cigarette dans le couloir, à l'abri des regards.",
    "Le contrôleur passe son ticket, vérifie les scellés et s'éloigne.",
    "La neige commence à tomber sur les caténaires et les phares s'allument.",
    "Quelqu'un tousse dans le wagon voisin, puis se tait aussitôt.",
    "Les aiguillages crissent sous la loco et le train s'ébranle doucement.",
]


class ServerGone(RuntimeError):
    """Le serveur n'a pas répondu deux fois de suite : il est mort ou gelé."""


@dataclass
class _State:
    """L'état partagé : l'instant de la mort du serveur, les requêtes en vol,
    les latences par phase, et les pannes notées. Le serveur est tenu pour mort
    après une double panne de connexion, ou cinq pannes consécutives de toute
    nature (un refus persistant, par exemple) — les pannes du juge ne comptent
    pas, les participants assurant la charge continue. Le drapeau
    `judge_running` fait attendre les participants au tour suivant pendant
    l'appel du juge (conception 7.2 : le juge tourne en solo)."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    stop: threading.Event = field(default_factory=threading.Event)
    judge_running: threading.Event = field(default_factory=threading.Event)
    dead_at: float | None = None
    in_flight: int = 0
    rounds: int = 0
    consecutive_failures: int = 0
    failures: list[str] = field(default_factory=list)
    latencies: dict[str, list[float]] = field(default_factory=dict)
    reported: dict[str, int] = field(default_factory=dict)

    def note(self, phase: str, seconds: float) -> None:
        with self.lock:
            self.latencies.setdefault(phase, []).append(seconds)
            self.consecutive_failures = 0

    def failure(self, phase: str, error: Exception, counted: bool = True) -> None:
        with self.lock:
            stamp = time.strftime("%H:%M:%S")
            self.failures.append(f"{stamp} {phase} : {error!r}")
            if counted and self.dead_at is None:
                self.consecutive_failures += 1
                if isinstance(error, ServerGone) or self.consecutive_failures >= 5:
                    self.dead_at = time.monotonic()

    def dead(self) -> bool:
        with self.lock:
            return self.dead_at is not None

    def finished(self) -> bool:
        """L'épreuve est finie : le serveur est mort, ou la durée est atteinte."""
        return self.stop.is_set() or self.dead()


class Client:
    """Une connexion persistante par fil ; une requête qui échoue est retentée
    une fois sur une connexion neuve avec un nouvel identifiant (le serveur
    refuse un identifiant encore vu : « Duplicate request ID »), puis le
    serveur est tenu pour mort."""

    def __init__(self, url: str, timeout: float) -> None:
        parsed = urlparse(url)
        self._host = parsed.hostname or "localhost"
        self._port = parsed.port or 80
        self._timeout = timeout
        self._local = threading.local()

    def _connection(self) -> http.client.HTTPConnection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)
            self._local.conn = conn
        return conn

    def _reset(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
        self._local.conn = None

    def request(self, method: str, path: str, body: dict | None = None) -> object:
        data = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"} if data is not None else {}
        for attempt in range(2):
            conn = self._connection()
            try:
                if attempt and body is not None and "rid" in body:
                    body["rid"] = f"{body['rid']}-r"
                    data = json.dumps(body).encode()
                conn.request(method, path, body=data, headers=headers)
                response = conn.getresponse()
                payload = response.read()
            except (http.client.HTTPException, OSError) as error:
                self._reset()
                if attempt:
                    raise ServerGone(f"{method} {path} : {error!r}") from error
                continue
            if response.status >= 400:
                raise RuntimeError(f"{method} {path} : HTTP {response.status} : {payload[:400]!r}")
            if not payload:
                return None
            try:
                return json.loads(payload)
            except json.JSONDecodeError:
                return payload.decode(errors="replace")
        raise AssertionError("inatteignable")


def summarize(latencies: list[float]) -> tuple[float, float]:
    if not latencies:
        return 0.0, 0.0
    return statistics.median(latencies), max(latencies)


def make_context(client: Client, seed: int, size: int) -> list[int]:
    """Un contexte synthétique de `size` tokens : des phrases du train, avec un
    début propre à la graine pour que les contextes des participants diffèrent."""
    rng = random.Random(seed)
    text = [f"Transcript de la partie {seed}."]
    counter = 0
    while True:
        text.append(" ".join(rng.choice(_PHRASES) for _ in range(3)))
        counter += 1
        if counter % 40 == 0:
            out = client.request("POST", "/tokenize",
                                 {"prompt": " ".join(text), "add_special_tokens": False})
            if len(out["tokens"]) >= size:
                break
    out = client.request("POST", "/tokenize",
                         {"prompt": " ".join(text), "add_special_tokens": False})
    return list(out["tokens"])[:size]


def make_filler(client: Client, size: int = 70000) -> list[int]:
    """Des tokens de remplissage, pour faire croître les contextes comme le
    transcript d'une partie : phrases du train, tokenisées par morceaux."""
    text = " ".join(_PHRASES) * 40
    tokens: list[int] = []
    while len(tokens) < size:
        out = client.request("POST", "/tokenize", {"prompt": text, "add_special_tokens": False})
        tokens += list(out["tokens"])
    return tokens[:size]


class Participant:
    """Un participant : son contexte, son tour (lot groupé puis générations
    contrainte), sa file d'avancement."""

    def __init__(self, index: int, client: Client, state: _State, digits: list[int],
                 top_logprobs: int, constraint: str, tirage: dict, segment_tokens: int,
                 branch_tail: list[list[int]], filler: list[int], start: int, growth: int,
                 segments: int, cap: int) -> None:
        self.index = index
        self.client = client
        self.state = state
        self.digits = digits
        self.top_logprobs = top_logprobs
        self.constraint = constraint
        self.tirage = tirage
        self.segment_tokens = segment_tokens
        self.branch_tail = branch_tail
        self.filler = filler
        self.segments = segments
        self.cap = cap
        self.growth = growth
        self.context: list[int] = make_context(client, seed=index + 1, size=start)
        self.priority = PRIORITY_START
        self._filler_at = 0
        self._rid = itertools.count()

    def _next_filler(self, count: int) -> list[int]:
        take = self.filler[self._filler_at : self._filler_at + count]
        self._filler_at = (self._filler_at + count) % len(self.filler)
        return take

    def lot(self) -> None:
        """Le lot groupé (spec III.2) : cinq branches, premier token seulement."""
        body = {
            "input_ids": [[*self.context, *tail] for tail in self.branch_tail],
            "sampling_params": {"max_new_tokens": 1, "temperature": 0.0},
            "return_logprob": True,
            "token_ids_logprob": self.digits,
            "top_logprobs_num": self.top_logprobs,
            "rid": [f"lim-{self.index}-{next(self._rid)}" for _ in range(len(self.branch_tail))],
            "priority": self.priority,
        }
        started = time.monotonic()
        self.state.in_flight += 1
        try:
            self.client.request("POST", "/generate", body)
        finally:
            self.state.in_flight -= 1
            self.state.note("lot", time.monotonic() - started)
        self.priority += PRIORITY_STEP

    def generate(self) -> None:
        """Une génération de parole ou de pensée (spec III.1, III.4) : courte,
        contrainte par le jeu de caractères de la fiche."""
        params: dict[str, object] = {
            "max_new_tokens": self.segment_tokens,
            "temperature": self.tirage.get("temperature", 1.0),
        }
        if self.tirage.get("top_k") is not None:
            params["top_k"] = self.tirage["top_k"]
        if self.tirage.get("top_p") is not None:
            params["top_p"] = self.tirage["top_p"]
        params["regex"] = self.constraint
        body = {
            "input_ids": self.context,
            "sampling_params": params,
            "rid": f"lim-{self.index}-{next(self._rid)}",
            "priority": self.priority,
        }
        started = time.monotonic()
        self.state.in_flight += 1
        try:
            out = self.client.request("POST", "/generate", body)
        finally:
            self.state.in_flight -= 1
            self.state.note("generation", time.monotonic() - started)
        result = out if isinstance(out, list) else [out]
        tokens = result[0]["output_ids"] if result else []
        # le transcript grossit : la sortie du participant y entre
        self.context += tokens
        self._hold_cap()
        self.priority += PRIORITY_STEP

    def _hold_cap(self) -> None:
        """Au plafond, le contexte garde son début et seule sa fin change,
        comme le prompt d'une partie : le cache de préfixes sert toujours.
        Couper le début (ce que faisait la version du 30 novembre à 1 h 50)
        donnait un préfixe neuf à chaque requête : 20 000 tokens à recalculer
        par requête, la file du serveur noyée — un faux effondrement."""
        if len(self.context) > self.cap:
            churn = min(TAIL_CHURN, self.cap // 2)
            self.context = self.context[:self.cap - churn] + self.context[-churn:]

    def grow(self) -> None:
        """La suite du transcript (les autres parlent, pensent, agissent)."""
        self.context += self._next_filler(self.growth)
        self._hold_cap()

    def size(self) -> int:
        return len(self.context)


class Recorder:
    """Le fil d'arrière-plan de détokenisations (recording.py) : fréquentes et
    courantes, de loin en loin le prompt entier."""

    def __init__(self, client: Client, state: _State, participants: list[Participant],
                 period: float, big_every: int) -> None:
        self.client = client
        self.state = state
        self.participants = participants
        self.period = period
        self.big_every = big_every
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="enregistrement", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join()

    def _run(self) -> None:
        n = 0
        while not self._stop.is_set() and not self.state.finished():
            n += 1
            big = n % self.big_every == 0
            started = time.monotonic()
            self.state.in_flight += 1
            try:
                context = self.participants[n % len(self.participants)].context
                if big:
                    tokens = context
                else:
                    at = len(context) // 2
                    tokens = context[at : at + 60]
                self.client.request("POST", "/detokenize",
                                    {"tokens": list(tokens), "skip_special_tokens": False})
            except Exception as error:
                self.state.failure("enregistrement", error)
                if self.state.dead():
                    return
            finally:
                self.state.in_flight -= 1
                self.state.note("enregistrement", time.monotonic() - started)
            self._stop.wait(self.period)


class Juge:
    """Un appel long et libre comme le juge de partie (conception 9) : une
    génération sans contrainte sur la fin d'un contexte, de loin en loin, en
    solo (les participants s'arrêtent pendant l'appel, conception 7.2)."""

    def __init__(self, client: Client, state: _State, participants: list[Participant],
                 interval: float, tokens: int, contexte: int) -> None:
        self.client = client
        self.state = state
        self.participants = participants
        self.interval = interval
        self.tokens = tokens
        self.contexte = contexte
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="juge", daemon=True)
        self._n = 0

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join()

    def _run(self) -> None:
        while not self._stop.is_set() and not self.state.finished():
            if self._stop.wait(self.interval):
                return
            self._appel()

    def _appel(self) -> None:
        self.state.judge_running.set()
        try:
            if self._stop.wait(1.0) or self.state.dead():
                return
            participant = self.participants[self._n % len(self.participants)]
            self._n += 1
            body = {
                "input_ids": list(participant.context[-self.contexte:]),
                "sampling_params": {"max_new_tokens": self.tokens, "temperature": 0.3},
                "rid": f"lim-juge-{self._n}",
            }
            started = time.monotonic()
            self.state.in_flight += 1
            try:
                self.client.request("POST", "/generate", body)
            except Exception as error:
                self.state.failure("juge", error, counted=False)
            finally:
                self.state.in_flight -= 1
                self.state.note("juge", time.monotonic() - started)
        finally:
            self.state.judge_running.clear()


def read_sheet(fiche: Path, reglages: Path) -> tuple[str, dict, int]:
    """La contrainte de la fiche et le tirage des réglages (les valeurs réelles
    du jeu, par défaut data/modeles/gemma-4-26b-a4b.toml et data/reglages/defaut.toml)."""
    sheet = tomllib.loads(fiche.read_text(encoding="utf-8"))
    game = tomllib.loads(reglages.read_text(encoding="utf-8"))
    constraint = sheet["generation"]["contrainte"]
    tirage = dict(game.get("tirage", {}))
    segment = int(game["generation"]["tokens_par_segment"])
    return constraint, tirage, segment


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--duree", type=float, default=600.0,
                        help="seconde de charge à soutenir (défaut : 600)")
    parser.add_argument("--participants", type=int, default=5)
    parser.add_argument("--contexte", type=int, default=3000,
                        help="taille des contextes au départ, en tokens (défaut : 3000)")
    parser.add_argument("--croissance", type=int, default=70,
                        help="tokens ajoutés au contexte par tour (défaut : 70)")
    parser.add_argument("--cap", type=int, default=60000,
                        help="taille maximale d'un contexte (défaut : 60000)")
    parser.add_argument("--segments", type=int, default=3,
                        help="générations contrainte par tour (défaut : 3)")
    parser.add_argument("--fiche", default=str(ROOT / "data" / "modeles" / "gemma-4-26b-a4b.toml"))
    parser.add_argument("--reglages", default=str(ROOT / "data" / "reglages" / "defaut.toml"))
    parser.add_argument("--sans-enregistrement", action="store_true",
                        help="sans le fil de détokenisations de l'enregistrement")
    parser.add_argument("--enregistrement-pas", type=float, default=0.05,
                        help="délai entre deux détokenisations du fil (défaut : 0,05 s)")
    parser.add_argument("--juge", type=float, default=300.0,
                        help="intervalle entre deux générations longues libres, "
                             "comme le juge de partie (défaut : 300 s ; 0 : coupé)")
    parser.add_argument("--juge-tokens", type=int, default=3000,
                        help="longueur maximale de la génération du juge (défaut : 3 000)")
    parser.add_argument("--juge-contexte", type=int, default=4500,
                        help="taille du contexte du juge, fin de contexte d'un "
                             "participant (défaut : 4 500)")
    parser.add_argument("--top", type=int, default=20, help="top_logprobs_num (défaut : 20)")
    parser.add_argument("--timeout", type=float, default=120.0,
                        help="délai maximal d'une requête (défaut : 120 s)")
    args = parser.parse_args()

    client = Client(args.url, args.timeout)
    print(f"serveur : {args.url}")
    try:
        info = client.request("GET", "/server_info")
    except Exception as error:
        print(f"serveur injoignable : {error!r}")
        return 2
    info = info if isinstance(info, dict) else {}
    print(f"modèle : {info.get('model_path', '?')} (max_running_requests : "
          f"{info.get('max_running_requests', '?')})")

    digits: list[int] = []
    for digit in "123456789":
        tokens = client.request("POST", "/tokenize",
                                {"prompt": digit, "add_special_tokens": False})["tokens"]
        if len(tokens) != 1:
            print(f"le chiffre {digit!r} n'est pas un token unique : {tokens}")
            return 2
        digits.append(tokens[0])

    constraint, tirage, segment = read_sheet(Path(args.fiche), Path(args.reglages))
    print(f"contrainte : {constraint!r}")
    print(f"tirage : {tirage} (tokens par segment : {segment})")

    filler = make_filler(client)
    branch_tail = [
        make_context(client, seed=100 + index, size=60) for index in range(5)
    ]

    state = _State()
    participants = [
        Participant(index, client, state, digits, args.top, constraint, tirage, segment,
                    branch_tail, filler, args.contexte, args.croissance, args.segments, args.cap)
        for index in range(args.participants)
    ]
    recorder = None
    if not args.sans_enregistrement:
        recorder = Recorder(client, state, participants, args.enregistrement_pas, big_every=20)
        recorder.start()
    juge = None
    if args.juge > 0:
        juge = Juge(client, state, participants, args.juge, args.juge_tokens, args.juge_contexte)
        juge.start()

    enregistrement = "sans" if args.sans_enregistrement else "actif"
    if args.juge > 0:
        juge_info = (f"juge toutes les {args.juge:.0f} s ({args.juge_tokens} tokens libres, "
                     f"contexte {args.juge_contexte})")
    else:
        juge_info = "juge coupé"
    print(f"charge : {args.participants} participants, contextes de {args.contexte} tokens "
          f"(+{args.croissance} par tour, plafond {args.cap}), {args.segments} générations "
          f"contrainte par tour, enregistrement {enregistrement}, {juge_info} "
          f"— {args.duree:.0f} s")

    def lane(participant: Participant) -> None:
        while not state.finished():
            while state.judge_running.is_set() and not state.finished():
                time.sleep(0.05)
            if state.finished():
                return
            try:
                participant.lot()
                for _ in range(participant.segments):
                    if state.finished():
                        return
                    participant.generate()
                participant.grow()
            except Exception as error:
                state.failure(f"participant {participant.index}", error)
                if state.dead():
                    return
            with state.lock:
                state.rounds += 1

    started = time.monotonic()
    deadline = started + args.duree
    last_report = 0.0
    exit_code = 0
    futures: list = []
    try:
        with ThreadPoolExecutor(max_workers=args.participants) as pool:
            futures = [pool.submit(lane, participant) for participant in participants]
            while time.monotonic() < deadline:
                time.sleep(1.0)
                now = time.monotonic()
                if state.dead():
                    break
                if now - last_report >= 10.0:
                    last_report = now
                    sizes = [p.size() for p in participants]
                    with state.lock:
                        window = [latence
                                  for phase, counts in state.latencies.items()
                                  for latence in counts[state.reported.get(phase, 0):]]
                        state.reported = {phase: len(counts)
                                          for phase, counts in state.latencies.items()}
                    if window:
                        detail = (f", latence min {min(window) * 1000:.0f}, médiane "
                                  f"{statistics.median(window) * 1000:.0f}, pire "
                                  f"{max(window) * 1000:.0f} ms ({len(window)} req.)")
                    else:
                        detail = ", latence : aucune requête"
                    print(f"t={now - started:5.0f} s : tours {state.rounds}, contextes "
                          f"{min(sizes)} à {max(sizes)} tokens, en vol {state.in_flight}"
                          f"{detail}, pannes {len(state.failures)}")
            state.stop.set()
        if state.dead():
            exit_code = 1
    except KeyboardInterrupt:
        state.stop.set()
        print("interrompue par Ctrl-C")
    finally:
        if recorder is not None:
            recorder.stop()
        if juge is not None:
            juge.stop()
        for future in futures:
            future.cancel()

    elapsed = time.monotonic() - started
    print()
    print(f"--- fin au bout de {elapsed:.0f} s "
          f"({'serveur mort' if state.dead() else 'serveur en vie'}) ---")
    latences = {}
    for phase in ("lot", "generation", "enregistrement", "juge"):
        counts = state.latencies.get(phase, [])
        median, worst = summarize(counts)
        latences[phase] = {"médiane_s": round(median, 4), "pire_s": round(worst, 4),
                           "nombre": len(counts)}
        print(f"{phase:15s} : {len(counts):6d} requêtes, médiane {median * 1000:8.1f} ms, "
              f"pire {worst * 1000:9.1f} ms")
    if state.failures:
        print(f"pannes : {len(state.failures)} (les douze premières)")
        for failure in state.failures[:12]:
            print(f"  {failure}")
    sizes = [p.size() for p in participants]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    RESULTS.mkdir(parents=True, exist_ok=True)
    report = RESULTS / f"limites-{stamp}.json"
    report.write_text(json.dumps({
        "horodatage": stamp,
        "url": args.url,
        "modele": info.get("model_path"),
        "parametres": vars(args) | {"fiche": str(Path(args.fiche).resolve()),
                                    "reglages": str(Path(args.reglages).resolve())},
        "duree_reelle": round(elapsed, 1),
        "serveur_mort": state.dead_at is not None,
        "mort_apres": round(state.dead_at - started, 1) if state.dead_at else None,
        "tours": state.rounds,
        "contextes_finaux": sizes,
        "pannes": state.failures,
        "latences": latences,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"rapport : {report}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
