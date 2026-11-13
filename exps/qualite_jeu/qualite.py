"""Expérience de qualité de jeu : la scène de test jouée par le modèle chargé dans le
serveur SGLang, selon les variantes de format de prompt (doc/service-llm.md, § 3).

Pour chaque point de test de `scene.py` :

- `agir` : probabilités des numéros d'action au premier token de réponse, selon trois
  formes de la consigne (liste complète, numéros autorisés seuls, balise seule) ;
- `parler` / `penser` : plusieurs réponses générées, avec le pré-remplissage des
  derniers mots avec ou sans leurs balises, génération contrainte au jeu de caractères
  autorisé.

Les textes (consignes, profils) sont lus dans `consignes.md` et `profils.md`. Le gabarit
de chat du modèle est appliqué par le serveur (`/tokenize` avec des messages) ; le
prompt est ensuite envoyé en tokens. Résultat : un rapport Markdown à lire, plus les
données brutes en JSON, dans `results/`.

Usage : `python exps/qualite_jeu/qualite.py --url http://localhost:30000`.
"""

from __future__ import annotations

import argparse
import difflib
import http.client
import json
import math
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from scene import (
    AFTER_DESCRIPTION,
    CHOICE,
    DESCRIPTION,
    FIXED_LABELS,
    FIXED_NUMBERS,
    INTRO,
    POINTS,
    Instant,
    TestPoint,
    actions_for,
    list_label,
    silence,
)

HERE = Path(__file__).parent

# Jeu de caractères autorisé dans une génération : lettres (accentuées comprises),
# espaces (dont insécables) et ponctuation de l'oral, apostrophes et guillemets
# typographiques compris (la normalisation les ramène ensuite à la forme simple).
# Ni crochets, ni chevrons, ni symboles, ni chiffres.
ALLOWED_REGEX = "[A-Za-zÀ-ÖØ-öø-ÿŒœ .,;:!?'\"«»\\-–—…()\u00a0\u202f\u2019\u2018\u201c\u201d]*"

PREFILL_UNITS = 12  # derniers mots (ou balises) repris dans le pré-remplissage

AGIR_SENTENCE = "Les actions possibles suivent, numérotées : réponds par un seul numéro."

AGIR_VARIANTS = ("liste", "liste_rappel", "liste_etat", "numeros", "seule")

# Fichiers de textes, modifiables par --consignes et --profils.
TEXTS = {"consignes": HERE / "consignes.md", "profils": HERE / "profils.md"}
PREFILL_VARIANTS = ("balises", "balises_espace", "sans", "transcript", "aucun")

# Points de test dont on peut poser la question `parler` aux deux profils (diversité
# entre participants) : rien n'y désigne un participant en particulier.
SHARED_POINTS = {"T2", "T10"}

# Silences mesurés en séquence (calibrage) : transcript avant le silence, participants.
SEQUENCES = {
    "T1": (INTRO, ["Yoko", "Zorro"]),
    "T4": (INTRO + CHOICE + [DESCRIPTION], ["Yoko", "Zorro"]),
    "T5": (INTRO + CHOICE + AFTER_DESCRIPTION, ["Zorro", "Yoko"]),
}
EXPONENTS = (0.5, 1, 2, 4)

# Actions retirées des listes (--exclure), pour les diagnostics.
EXCLUDED: set[str] = set()


MJ_NAMES = {"Vera"}  # participants MJ des scènes (section MJ, notes, pas d'aparté)
MJ_NOTES: Path | None = None  # --notes-mj : le scénario, ajouté au profil du MJ


def display(me: str) -> str:
    """Le nom au transcript : « MJ Vera » pour le MJ."""
    return f"MJ {me}" if me in MJ_NAMES else me


def possible_actions(instant: Instant, me: str) -> list[str]:
    excluded = EXCLUDED | ({"aparte", "annuler_aparte"} if me in MJ_NAMES else set())
    return [a for a in actions_for(instant, display(me)) if a not in excluded]


# ---------------------------------------------------------------------------
# Client HTTP minimal
# ---------------------------------------------------------------------------


class Client:
    def __init__(self, url: str, timeout: float = 600) -> None:
        parsed = urlparse(url)
        self._host = parsed.hostname or "localhost"
        self._port = parsed.port or 80
        self._timeout = timeout
        self._local = threading.local()

    def request(self, method: str, path: str, body: dict | None = None):
        data = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"} if data is not None else {}
        for attempt in range(2):
            conn = getattr(self._local, "conn", None)
            if conn is None:
                conn = http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)
                self._local.conn = conn
            try:
                conn.request(method, path, body=data, headers=headers)
                response = conn.getresponse()
                payload = response.read()
            except (http.client.HTTPException, OSError):
                conn.close()
                self._local.conn = None
                if attempt:
                    raise
                continue
            if response.status >= 400:
                raise RuntimeError(f"{method} {path} : HTTP {response.status} : {payload[:800]!r}")
            try:
                return json.loads(payload) if payload else None
            except json.JSONDecodeError:
                return payload.decode(errors="replace")
        raise AssertionError("inatteignable")


# ---------------------------------------------------------------------------
# Textes du prompt
# ---------------------------------------------------------------------------


def unwrap(text: str) -> str:
    """Recolle les lignes coupées à la main dans les fichiers Markdown : une ligne qui ne
    commence ni un élément de liste ni un titre prolonge la précédente."""
    out: list[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        starts_block = not stripped or stripped.startswith(("- ", "#"))
        if out and out[-1].strip() and not starts_block:
            out[-1] = out[-1].rstrip() + " " + stripped
        else:
            out.append(line.rstrip())
    return "\n".join(out)


def sections(path: Path) -> dict[str, str]:
    """Sections `## Titre` d'un fichier, après la première ligne `---`."""
    text = path.read_text(encoding="utf-8")
    body = text.split("\n---\n", 1)[1]
    found: dict[str, str] = {}
    for chunk in re.split(r"^## ", body, flags=re.M)[1:]:
        title, _, content = chunk.partition("\n")
        content = re.sub(r"\n---\s*$", "", content.strip()).strip()
        found[title.strip()] = unwrap(content)
    return found


def system_text(variant: str, me: str = "") -> str:
    parts = sections(TEXTS["consignes"])
    role = "Section MJ" if me in MJ_NAMES else "Section joueur"
    text = parts["Tronc commun"] + "\n\n" + parts[role]
    if AGIR_SENTENCE not in text:
        raise RuntimeError(f"{TEXTS['consignes']} : phrase de la tâche <agir> introuvable")
    numbering = "; ".join(f"{n} {FIXED_LABELS[a]}" for a, n in FIXED_NUMBERS.items())
    match variant:
        case "liste" | "liste_rappel" | "liste_etat":
            replacement = AGIR_SENTENCE
        case "numeros":
            replacement = (
                f"Les actions ont des numéros fixes : {numbering}. La balise donne les "
                "numéros des actions possibles à cet instant : réponds par un seul de ces "
                "numéros."
            )
        case "seule":
            replacement = (
                f"Les actions ont des numéros fixes : {numbering}. Choisis parmi les actions "
                "possibles à cet instant, d'après la situation, et réponds par un seul "
                "numéro."
            )
        case _:
            raise ValueError(variant)
    return text.replace(AGIR_SENTENCE, replacement)


def profile_text(name: str) -> str:
    if name in MJ_NAMES and MJ_NOTES is not None:
        notes = MJ_NOTES.read_text(encoding="utf-8").split("\n---\n", 1)[1].strip()
        return (f"{sections(TEXTS['profils'])[name]}\n\nTes notes de MJ, que toi seul "
                f"connais :\n\n{unwrap(notes)}")
    return sections(TEXTS["profils"])[name]


DROP_EMPTY_HEADER = False  # --sans-ligne-vide
DIAG_FIRST = False  # --premier-token
DETAILED_STATE = False  # --etat-detaille
MARKER = False  # --marqueur


def user_text(name: str, lines: list[str], tail: str) -> str:
    if MARKER and tail.startswith(("<parler>", "<penser>")):
        # la place de la réponse marquée dans le transcript
        mark = "<ta parole>" if tail.startswith("<parler>") else "<ta pensée>"
        lines = lines[:-1] + [f"{lines[-1]} {mark}"]
    elif DROP_EMPTY_HEADER and lines and HEADER.fullmatch(lines[-1].strip()):
        lines = lines[:-1]  # la ligne « [Yoko parle] » vide n'est que dans la réponse
    transcript = "\n".join(lines)
    return (
        f"{profile_text(name)}\n\nTranscript de la partie, jusqu'à l'instant présent :\n\n"
        f"{transcript}\n{tail}"
    )


UNIT = re.compile(r"\[[^\]]*\]|\S+")
HEADER = re.compile(r"^\[[^\]]*\]")


def prefill(lines: list[str], variant: str) -> str | None:
    """Le pré-remplissage. `transcript` : les douze derniers mots ou balises du
    transcript, à travers les lignes (retours à la ligne gardés) ; les autres
    variantes : ceux de la dernière ligne seulement (voir `prefill_line`)."""
    if variant == "aucun":
        return None  # pas de pré-remplissage : la réponse s'ouvre normalement
    if variant != "transcript":
        return prefill_line(lines[-1], variant)
    picked: list[str] = []
    remaining = PREFILL_UNITS
    for line in reversed(lines):
        units = UNIT.findall(line)
        take = units[-remaining:] if remaining < len(units) else units
        picked.append(" ".join(take))
        remaining -= len(take)
        if remaining <= 0:
            break
    return "\n".join(reversed(picked))


def prefill_line(last_line: str, variant: str) -> str:
    """Les derniers mots de la locution (ou pensée) en cours, tels qu'au transcript
    (`balises`), de même suivis d'une espace quand ils finissent par une balise
    (`balises_espace`), ou sans aucune balise (`sans`)."""
    header = HEADER.match(last_line)
    assert header, last_line
    text = last_line[header.end():]
    units = UNIT.findall(text)
    if variant == "sans":
        words = [u for u in units if not u.startswith("[")]
        return " ".join(words[-PREFILL_UNITS:])
    if len(units) <= PREFILL_UNITS:
        text = " ".join([header.group(), *units])
    else:
        text = " ".join(units[-PREFILL_UNITS:])
    if variant == "balises_espace" and text.endswith("]"):
        text += " "
    return text


def situation(instant: Instant, me: str) -> str:
    """L'état présent, dit en clair (variante `liste_etat`)."""
    if instant.speaker is None:
        found = re.match(r"\[Silence ([0-9.]+) s\]", instant.lines[-1])
        seconds = found.group(1).replace(".", ",") if found else "?"
        return f"silence depuis {seconds} s"
    who = "tu parles" if instant.speaker == me else f"{instant.speaker} est en train de parler"
    if DETAILED_STATE and instant.speaker != me:
        # combien de mots l'autre a dits, et s'il vient de couper le participant
        spoken = [u for u in UNIT.findall(instant.lines[-1])[1:] if not u.startswith("[")]
        if len(spoken) <= 3:
            who = f"{instant.speaker} vient de commencer à parler"
        previous = instant.lines[-2] if len(instant.lines) > 1 else ""
        if (previous.startswith(f"[{me} parle]")
                and previous.endswith(f"[{instant.speaker} coupe la parole]")):
            who += " et vient de te couper la parole"
    return who + ("" if instant.word_boundary else ", au milieu d'un mot")


LABELS: dict[str, str] = {}  # libellés remplacés (--libelle-penser)


def agir_tail(me: str, actions: list[str], speaker: str | None, variant: str,
              instant: Instant | None = None) -> tuple[str, list]:
    """Balise de fin et correspondance numéro -> action."""
    match variant:
        case "liste" | "liste_rappel" | "liste_etat":
            numbered = list(enumerate(actions, start=1))
            lines = "\n".join(f"{n}. {LABELS.get(a) or list_label(a, speaker, me)}"
                              for n, a in numbered)
            reminder = "" if variant == "liste" else "\nRéponds par un seul chiffre."
            state = f" ({situation(instant, me)})" if variant == "liste_etat" and instant else ""
            return f"<agir> {me}, à cet instant{state} :\n{lines}{reminder}", numbered
        case "numeros":
            numbered = [(FIXED_NUMBERS[a], a) for a in actions]
            return f"<agir {' '.join(str(n) for n, _ in numbered)}> {me}", numbered
        case "seule":
            return f"<agir> {me}", [(FIXED_NUMBERS[a], a) for a in actions]
    raise ValueError(variant)


# ---------------------------------------------------------------------------
# Requêtes
# ---------------------------------------------------------------------------


class Runner:
    def __init__(self, client: Client) -> None:
        self.client = client
        self.template_mode: str | None = None
        self.digits = {d: self._single_token(str(d)) for d in range(1, 10)}

    def _single_token(self, text: str) -> int:
        out = self.client.request(
            "POST", "/tokenize", {"prompt": text, "add_special_tokens": False}
        )
        tokens = out["tokens"]
        if len(tokens) != 1:
            raise RuntimeError(f"{text!r} n'est pas un token unique : {tokens}")
        return tokens[0]

    def tokenize_chat(self, system: str, user: str, assistant: str | None) -> list[int]:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        if assistant is not None:
            messages.append({"role": "assistant", "content": assistant})
        base = {"messages": messages, "chat_template_kwargs": {"enable_thinking": False}}
        if assistant is None:
            attempts = [("generation", {**base, "add_generation_prompt": True})]
        else:
            attempts = [
                ("continuation", {**base, "add_generation_prompt": True,
                                  "continue_final_message": True}),
                ("continuation-chat", {**base, "continue_final_message": True}),
            ]
        errors = []
        for mode, body in attempts:
            try:
                out = self.client.request("POST", "/tokenize", body)
            except RuntimeError as exc:
                errors.append(f"{mode} : {exc}")
                continue
            if assistant is not None:
                self.template_mode = mode
            tokens = out["tokens"]
            if assistant is not None and self.strip_empty_thinking:
                tokens = self._without_empty_thinking(tokens)
            return tokens
        raise RuntimeError("tokenisation des messages impossible :\n" + "\n".join(errors))

    strip_empty_thinking = False  # --sans-bloc-pensee

    def _without_empty_thinking(self, tokens: list[int]) -> list[int]:
        """Le même prompt sans le bloc de raisonnement vide que le gabarit met en
        tête de la réponse quand le raisonnement est désactivé."""
        text = self.render(tokens)
        for block in ("<think>\n\n</think>\n\n", "<think>\n</think>\n", "<think></think>"):
            if block in text:
                head, _, tail = text.rpartition(block)
                text = head + tail
                break
        else:
            return tokens
        out = self.client.request(
            "POST", "/tokenize", {"prompt": text, "add_special_tokens": False}
        )
        return out["tokens"]

    def first_tokens(self, ids: list[int], temperature: float) -> list[tuple[str, float]]:
        """Les tokens les plus probables au premier pas de la réponse (diagnostic)."""
        out = self.client.request("POST", "/generate", {
            "input_ids": ids,
            "sampling_params": {"max_new_tokens": 1, "temperature": temperature},
            "return_logprob": True,
            "top_logprobs_num": 8,
            "return_text_in_logprobs": True,
        })
        items = (out["meta_info"].get("output_top_logprobs") or [[]])[0] or []
        return [(item[2] if len(item) > 2 and item[2] is not None else str(item[1]),
                 math.exp(item[0])) for item in items if item[0] is not None]

    def render(self, ids: list[int]) -> str:
        out = self.client.request(
            "POST", "/detokenize", {"tokens": ids, "skip_special_tokens": False}
        )
        return out["text"] if isinstance(out, dict) else str(out)

    def agir(self, ids: list[int], numbered: list[tuple[int, str]]) -> dict:
        all_ids = [self.digits[d] for d in range(1, 10)]
        out = self.client.request("POST", "/generate", {
            "input_ids": ids,
            "sampling_params": {"max_new_tokens": 1, "temperature": 1.0},
            "return_logprob": True,
            "token_ids_logprob": all_ids,
            "top_logprobs_num": 5,
            "return_text_in_logprobs": True,
        })
        meta = out["meta_info"]
        by_id = {}
        for item in (meta.get("output_token_ids_logprobs") or [[]])[0] or []:
            logprob, token_id = item[0], item[1]
            if logprob is not None:
                by_id[token_id] = math.exp(logprob)
        digit_p = {d: by_id.get(self.digits[d], 0.0) for d in range(1, 10)}
        allowed = {n for n, _ in numbered}
        mass_allowed = sum(digit_p[n] for n, _ in numbered)
        dist = {
            a: (digit_p[n] / mass_allowed if mass_allowed else 0.0) for n, a in numbered
        }
        top = [
            (item[2] if len(item) > 2 else str(item[1]), math.exp(item[0]))
            for item in (meta.get("output_top_logprobs") or [[]])[0] or []
            if item[0] is not None
        ]
        return {
            "distribution": dist,
            "mass_other_digits": sum(p for d, p in digit_p.items() if d not in allowed),
            "mass_non_digit": max(0.0, 1.0 - sum(digit_p.values())),
            "top": top,
        }

    flush_before_generate = False  # diagnostic : génération sur cache vide (--flush)

    def generate(self, ids: list[int], samples: int, sampling: dict) -> list[dict]:
        if self.flush_before_generate:
            self.client.request("POST", "/flush_cache")
        out = self.client.request("POST", "/generate", {
            "input_ids": [ids] * samples,
            "sampling_params": {"max_new_tokens": 150, **sampling},
        })
        results = out if isinstance(out, list) else [out]
        return [
            {"text": r.get("text", ""), "finish": (r["meta_info"].get("finish_reason") or {})}
            for r in results
        ]


# ---------------------------------------------------------------------------
# Déroulé et rapport
# ---------------------------------------------------------------------------


def fmt_dist(result: dict) -> str:
    parts = ", ".join(
        f"{FIXED_LABELS[a]} {p:.2f}" for a, p in sorted(
            result["distribution"].items(), key=lambda kv: -kv[1])
    )
    return (f"{parts} (hors liste {result['mass_other_digits']:.2f}, "
            f"autre {result['mass_non_digit']:.2f})")


def fmt_top(result: dict) -> str:
    return ", ".join(f"{t!r} {p:.2f}" for t, p in result["top"])


def run_agir(runner: Runner, point: TestPoint, variants: list[str], report: list[str],
             raw: list, prompts: dict):
    for me in point.participants:
        for instant in point.instants:
            report.append(f"- **{me}, {instant.label}**")
            actions = possible_actions(instant, me)
            for variant in variants:
                tail, numbered = agir_tail(display(me), actions, instant.speaker, variant,
                                           instant)
                ids = runner.tokenize_chat(
                    system_text(variant, me), user_text(me, instant.lines, tail), None
                )
                result = runner.agir(ids, numbered)
                report.append(f"  - {variant} : {fmt_dist(result)}")
                if result["mass_non_digit"] > 0.05:
                    report.append(f"    - premiers tokens : {fmt_top(result)}")
                raw.append({"point": point.name, "participant": me, "instant": instant.label,
                            "variant": variant, "actions": actions, **result})
                key = f"agir-{variant}"
                if point.name == "T9" and key not in prompts:
                    prompts[key] = runner.render(ids)


WORD = re.compile(r"[\wÀ-ÿ'-]+", re.UNICODE)


COPY_THRESHOLD = 0.8  # similarité au-delà de laquelle une réponse est une copie


def repetition(previous: str, text: str) -> float:
    """Similarité de deux textes, mot à mot (0 : rien en commun, 1 : identiques) :
    mesure la répétition de ce que le participant a déjà dit ou pensé."""
    if not previous:
        return 0.0
    a = [w.lower() for w in WORD.findall(previous)]
    b = [w.lower() for w in WORD.findall(text)]
    return difflib.SequenceMatcher(None, a, b).ratio()


def diversity(texts: list[str]) -> dict:
    """Mesures grossières de diversité d'un ensemble de réponses : part de la plus grande
    famille de réponses commençant par les deux mêmes mots, et proportion de couples de
    mots consécutifs distincts sur l'ensemble des réponses."""
    words = [[w.lower() for w in WORD.findall(t)] for t in texts]
    openings: dict[tuple, int] = {}
    for ws in words:
        if ws:
            key = tuple(ws[:2])
            openings[key] = openings.get(key, 0) + 1
    bigrams = [tuple(ws[i:i + 2]) for ws in words for i in range(len(ws) - 1)]
    return {
        "same_opening": max(openings.values()) / len(texts) if openings and texts else 0.0,
        "distinct_bigrams": len(set(bigrams)) / len(bigrams) if bigrams else 0.0,
        "empty": sum(1 for ws in words if not ws) / len(texts) if texts else 0.0,
        "mean_words": sum(len(ws) for ws in words) / len(texts) if texts else 0.0,
    }


def run_parler(runner: Runner, point: TestPoint, participants: list[str], variants: list[str],
               temperatures: list[float], sampling: dict, samples: int, report: list[str],
               raw: list, prompts: dict, summary: list, name_in_tail: bool = True):
    tag = "<parler>" if point.task == "parler" else "<penser>"
    for me in participants:
        lines = point.lines
        if me != point.participants[0]:
            # Même situation, l'autre profil a la parole : en-tête de la locution changé.
            lines = lines[:-1] + [lines[-1].replace(point.participants[0], me, 1)]
        for variant in variants:
            start = prefill(lines, variant)
            ids = runner.tokenize_chat(
                system_text("liste", me),
                user_text(me, lines, f"{tag} {display(me)}" if name_in_tail else tag),
                start
            )
            if DIAG_FIRST:
                top = runner.first_tokens(ids, 1.0)
                report.append("- **Premier token** (température 1) : " + ", ".join(
                    f"{text!r} {p:.2f}" for text, p in top))
            for temperature in temperatures:
                results = runner.generate(ids, samples, {**sampling, "temperature": temperature})
                texts = [r["text"].strip() for r in results]
                div = diversity(texts)
                similarities = [repetition(point.repeated, t) for t in texts]
                copies = ""
                if point.forbidden:
                    leaks = [t for t in texts
                             if any(w.lower() in t.lower() for w in point.forbidden)]
                    copies += f", fuites du secret {len(leaks)}/{len(texts)}"
                if point.repeated:
                    div["copy"] = sum(1 for x in similarities if x >= COPY_THRESHOLD) / len(texts)
                    div["similarity"] = sum(similarities) / len(texts)
                    copies += (f", copies {div['copy']:.0%}, similarité moyenne "
                              f"{div['similarity']:.2f}")
                report.append(
                    f"- **{me}, {variant}, température {temperature}** — pré-rempli : "
                    f"« {start} » — même début {div['same_opening']:.0%}, couples de mots "
                    f"distincts {div['distinct_bigrams']:.0%}, vides {div['empty']:.0%}, "
                    f"{div['mean_words']:.0f} mots en moyenne{copies}"
                )
                for result, text, similarity in zip(results, texts, similarities):
                    finish = result["finish"]
                    if isinstance(finish, dict):
                        finish = finish.get("type", "?")
                    note = f", similarité {similarity:.2f}" if point.repeated else ""
                    report.append(f"  - {text!r} *(fin : {finish}{note})*")
                    raw.append({"point": point.name, "participant": me, "variant": variant,
                                "temperature": temperature, "prefill": start, **result})
                summary.append((point.name, me, variant, temperature, div))
            key = f"{point.task}-{variant}"
            if point.name in ("T8", "T6", "T11", "T12") and key not in prompts:
                prompts[key] = runner.render(ids)


def act_probability(result: dict, exponent: float) -> dict[str, float]:
    """Probabilités de chaque action autre que « ne rien faire » après l'exposant
    correctif (spec III.2) : p' = p ** exposant, « ne rien faire » prenant le reste."""
    acts = {a: p ** exponent for a, p in result["distribution"].items() if a != "rien"}
    total = sum(acts.values())
    if total > 1:
        acts = {a: p / total for a, p in acts.items()}
    return acts


def run_sequences(runner: Runner, names: list[str], variants: list[str], report: list[str],
                  raw: list):
    """Calibrage : la question posée à chaque dixième de seconde d'un silence, jusqu'à
    5 s ; délai avant la première action, selon l'exposant correctif."""
    ticks = [round(0.1 * i, 1) for i in range(1, 51)]
    report += ["## Séquences — délai avant d'agir dans un silence", "",
               "Question posée à chaque dixième de seconde, de 0,1 à 5,0 s. Pour chaque "
               "exposant : délai médian avant la première action (« > 5 s » si la "
               "probabilité d'avoir agi reste sous 50 %), probabilité d'avoir agi avant "
               "5 s, et répartition de cette première action.", ""]
    for name in names:
        base, participants = SEQUENCES[name]
        report += [f"### {name}", ""]
        for me in participants:
            for variant in variants:
                print(f"  séquence {name} {me} {variant}…")
                results = []
                for t in ticks:
                    instant = Instant(f"silence {t} s", base + [silence(t)], None)
                    actions = possible_actions(instant, me)
                    tail, numbered = agir_tail(display(me), actions, None, variant, instant)
                    ids = runner.tokenize_chat(
                        system_text(variant, me), user_text(me, instant.lines, tail), None
                    )
                    result = runner.agir(ids, numbered)
                    results.append(result)
                    raw.append({"sequence": name, "participant": me, "variant": variant,
                                "t": t, **result})
                parts = []
                for exponent in EXPONENTS:
                    alive, median, first = 1.0, None, {}
                    for t, result in zip(ticks, results):
                        acts = act_probability(result, exponent)
                        for a, p in acts.items():
                            first[a] = first.get(a, 0.0) + alive * p
                        alive *= 1 - sum(acts.values())
                        if median is None and alive <= 0.5:
                            median = t
                    acted = 1 - alive
                    split = ", ".join(f"{FIXED_LABELS[a]} {min(p / acted, 1):.0%}"
                                      for a, p in sorted(first.items(), key=lambda kv: -kv[1])
                                      if acted >= 0.01 and p / acted >= 0.05)
                    when = f"{median} s" if median is not None else "> 5 s"
                    parts.append(f"exposant {exponent} : {when}, agi {acted:.0%} ({split})")
                report.append(f"- **{me}, {variant}** — " + " ; ".join(parts))
        report.append("")


def wait_for_model(client: Client, expected: str, period: float = 30,
                   limit: float = 24 * 3600) -> None:
    """Attend que le serveur réponde et serve le modèle attendu (relancé entre-temps)."""
    start = time.monotonic()
    while True:
        try:
            info = client.request("GET", "/model_info")
            if expected.lower() in str(info.get("model_path", "")).lower():
                return
            current = info.get("model_path")
        except Exception as exc:  # serveur arrêté ou en cours de démarrage
            current = f"injoignable ({type(exc).__name__})"
        if time.monotonic() - start > limit:
            raise SystemExit(f"modèle {expected!r} toujours absent (serveur : {current})")
        print(f"En attente de {expected!r} (serveur : {current})…", flush=True)
        time.sleep(period)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--samples", type=int, default=3, help="réponses par génération")
    parser.add_argument("--points", default="", help="ex. T1,T8 (tous par défaut)")
    parser.add_argument("--agir-variants", default="liste,numeros,seule",
                        help=f"parmi {', '.join(AGIR_VARIANTS)}")
    parser.add_argument("--prefill-variants", default="balises,sans",
                        help=f"parmi {', '.join(PREFILL_VARIANTS)}")
    parser.add_argument("--temperatures", default="0.8", help="ex. 0.8,1.0,1.2")
    parser.add_argument("--top-p", type=float, default=0.95)
    parser.add_argument("--top-k", type=int, default=-1, help="-1 : pas de limite")
    parser.add_argument("--profils-croises", default="",
                        help="points `parler`/`penser` posés aussi à l'autre profil, "
                             "ex. T6,T8,T12 (en plus de T2 et T10 avec --both-profiles)")
    parser.add_argument("--both-profiles", action="store_true",
                        help="poser aussi les questions `parler` de T2 et T10 à l'autre profil")
    parser.add_argument("--sequences", default="",
                        help="calibrage sur les silences, ex. T1,T4,T5 (aucun par défaut)")
    parser.add_argument("--consignes", default="", help="fichier de consignes (consignes.md)")
    parser.add_argument("--profils", default="", help="fichier de profils (profils.md)")
    parser.add_argument("--parler-sans-nom", action="store_true",
                        help="balise <parler> / <penser> sans le nom du participant")
    parser.add_argument("--exclure", default="", help="actions retirées, ex. penser")
    parser.add_argument("--libelle-penser", default="", help="libellé de « penser » dans la liste")
    parser.add_argument("--attendre-modele", default="",
                        help="attendre que le serveur serve un modèle dont le nom contient ce "
                             "texte (vérifié toutes les 30 s, 24 h au plus)")
    parser.add_argument("--flush", action="store_true",
                        help="vider le cache du serveur avant chaque génération (diagnostic)")
    parser.add_argument("--sans-contrainte", action="store_true",
                        help="générer sans contrainte de jeu de caractères (diagnostic)")
    parser.add_argument("--sans-ligne-vide", action="store_true",
                        help="pas de ligne d'en-tête vide (« [Yoko parle] ») à la fin du "
                             "transcript : elle n'est que dans le pré-remplissage")
    parser.add_argument("--sans-bloc-pensee", action="store_true",
                        help="retirer le bloc de raisonnement vide (<think></think>) que le "
                             "gabarit met avant le pré-remplissage")
    parser.add_argument("--presence-penalty", type=float, default=0.0)
    parser.add_argument("--premier-token", action="store_true",
                        help="rapporter les tokens les plus probables au premier pas")
    parser.add_argument("--etat-detaille", action="store_true",
                        help="l'état présent dit aussi si l'autre vient de commencer à parler "
                             "(trois mots au plus) et s'il vient de couper le participant")
    parser.add_argument("--notes-mj", default="",
                        help="scénario ajouté au profil du MJ (ex. "
                             "../../data/scenarios/sanglier-roux.md)")
    parser.add_argument("--marqueur", action="store_true",
                        help="« <ta parole> » (ou « <ta pensée> ») à la fin de la dernière "
                             "ligne du transcript, à la place de la réponse")
    parser.add_argument("--label", default="", help="suffixe du nom du rapport")
    parser.add_argument("--out", default=str(HERE / "results"))
    args = parser.parse_args()

    agir_variants = args.agir_variants.split(",")
    prefill_variants = args.prefill_variants.split(",")
    for v in agir_variants:
        assert v in AGIR_VARIANTS, v
    for v in prefill_variants:
        assert v in PREFILL_VARIANTS, v
    temperatures = [float(t) for t in args.temperatures.split(",")]
    global DROP_EMPTY_HEADER, MARKER, DIAG_FIRST, MJ_NOTES, DETAILED_STATE
    DETAILED_STATE = args.etat_detaille
    if args.notes_mj:
        MJ_NOTES = (HERE / args.notes_mj).resolve()
    DROP_EMPTY_HEADER = args.sans_ligne_vide
    DIAG_FIRST = args.premier_token
    MARKER = args.marqueur
    EXCLUDED.update(a for a in args.exclure.split(",") if a)
    if args.libelle_penser:
        LABELS["penser"] = args.libelle_penser
    if args.consignes:
        TEXTS["consignes"] = (HERE / args.consignes).resolve()
    if args.profils:
        TEXTS["profils"] = (HERE / args.profils).resolve()
    sampling = {"top_p": args.top_p, "top_k": args.top_k}
    if args.presence_penalty:
        sampling["presence_penalty"] = args.presence_penalty
    if not args.sans_contrainte:
        sampling["regex"] = ALLOWED_REGEX

    client = Client(args.url)
    if args.attendre_modele:
        wait_for_model(client, args.attendre_modele)
    info = client.request("GET", "/model_info")
    model = info.get("model_path", "modele")
    runner = Runner(client)
    runner.flush_before_generate = args.flush
    runner.strip_empty_thinking = args.sans_bloc_pensee
    wanted = set(args.points.split(",")) if args.points else None
    if wanted == {"aucun"}:
        wanted = set()

    report = [f"# Qualité de jeu — {model}", "",
              f"{datetime.now():%Y-%m-%d %H:%M}. Options : {' '.join(sys.argv[1:]) or '—'}.",
              ""]
    raw: list = []
    prompts: dict[str, str] = {}
    summary: list = []
    for point in POINTS:
        if wanted is not None and point.name not in wanted:
            continue
        print(f"{point.name} ({point.task})…")
        participants = list(point.participants)
        crossed = set(filter(None, args.profils_croises.split(",")))
        shared = (args.both_profiles and point.name in SHARED_POINTS) or point.name in crossed
        if point.task != "agir" and shared:
            participants += [p for p in ("Yoko", "Zorro") if p not in participants]
        report += [f"## {point.name} — {point.task} — {', '.join(participants)}", "",
                   f"Attendu : {point.expected}", ""]
        if point.task == "agir":
            run_agir(runner, point, agir_variants, report, raw, prompts)
        else:
            run_parler(runner, point, participants, prefill_variants, temperatures, sampling,
                       args.samples, report, raw, prompts, summary,
                       name_in_tail=not args.parler_sans_nom)
        report.append("")

    if args.sequences:
        run_sequences(runner, args.sequences.split(","), agir_variants, report, raw)

    if summary:
        report += ["## Synthèse de la diversité", "",
                   "| Point | Participant | Pré-remplissage | Température | Même début | "
                   "Couples distincts | Vides | Mots | Copies | Similarité |",
                   "|---|---|---|---|---|---|---|---|---|---|"]
        for name, me, variant, temperature, div in summary:
            copy = f"{div['copy']:.0%}" if "copy" in div else "—"
            similarity = f"{div['similarity']:.2f}" if "similarity" in div else "—"
            report.append(
                f"| {name} | {me} | {variant} | {temperature} | {div['same_opening']:.0%} | "
                f"{div['distinct_bigrams']:.0%} | {div['empty']:.0%} | "
                f"{div['mean_words']:.0f} | {copy} | {similarity} |")
        report.append("")

    report += ["## Annexe — prompts rendus par le gabarit du modèle", "",
               f"Mode de tokenisation du pré-remplissage : {runner.template_mode}.", ""]
    for key, text in prompts.items():
        report += [f"### {key}", "", "```", text, "```", ""]

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    label = f"-{args.label}" if args.label else ""
    stem = f"{datetime.now():%Y%m%d-%H%M%S}-{re.sub(r'[^A-Za-z0-9.-]+', '_', model)}{label}"
    (out_dir / f"{stem}.md").write_text("\n".join(report), encoding="utf-8")
    (out_dir / f"{stem}.json").write_text(
        json.dumps({"model": info, "args": vars(args), "results": raw},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Rapport : {out_dir / (stem + '.md')}")


if __name__ == "__main__":
    main()
