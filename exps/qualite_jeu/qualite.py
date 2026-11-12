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
import http.client
import json
import math
import re
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from scene import (
    FIXED_LABELS,
    FIXED_NUMBERS,
    POINTS,
    TestPoint,
    actions_for,
    list_label,
)

HERE = Path(__file__).parent

# Jeu de caractères autorisé dans une génération : lettres (accentuées comprises),
# espaces (dont insécables) et ponctuation de l'oral. Ni crochets, ni chevrons, ni
# symboles, ni chiffres.
ALLOWED_REGEX = "[A-Za-zÀ-ÖØ-öø-ÿŒœ .,;:!?'\"«»\\-–—…()  ]*"

PREFILL_UNITS = 12  # derniers mots (ou balises) repris dans le pré-remplissage

AGIR_SENTENCE = "Les actions possibles suivent, numérotées : réponds par un seul numéro."

AGIR_VARIANTS = ("liste", "numeros", "seule")
PREFILL_VARIANTS = ("balises", "sans")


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


def system_text(variant: str) -> str:
    parts = sections(HERE / "consignes.md")
    text = parts["Tronc commun"] + "\n\n" + parts["Section joueur"]
    if AGIR_SENTENCE not in text:
        raise RuntimeError("consignes.md : phrase de la tâche <agir> introuvable")
    numbering = "; ".join(f"{n} {FIXED_LABELS[a]}" for a, n in FIXED_NUMBERS.items())
    match variant:
        case "liste":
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
    return sections(HERE / "profils.md")[name]


def user_text(name: str, lines: list[str], tail: str) -> str:
    transcript = "\n".join(lines)
    return (
        f"{profile_text(name)}\n\nTranscript de la partie, jusqu'à l'instant présent :\n\n"
        f"{transcript}\n{tail}"
    )


UNIT = re.compile(r"\[[^\]]*\]|\S+")
HEADER = re.compile(r"^\[[^\]]*\]")


def prefill(last_line: str, variant: str) -> str:
    """Les derniers mots de la locution (ou pensée) en cours, tels qu'au transcript
    (`balises`), ou sans aucune balise (`sans`)."""
    header = HEADER.match(last_line)
    assert header, last_line
    text = last_line[header.end():]
    units = UNIT.findall(text)
    if variant == "sans":
        words = [u for u in units if not u.startswith("[")]
        return " ".join(words[-PREFILL_UNITS:])
    if len(units) <= PREFILL_UNITS:
        return " ".join([header.group(), *units])
    return " ".join(units[-PREFILL_UNITS:])


def agir_tail(me: str, actions: list[str], speaker: str | None, variant: str) -> tuple[str, list]:
    """Balise de fin et correspondance numéro -> action."""
    match variant:
        case "liste":
            numbered = list(enumerate(actions, start=1))
            lines = "\n".join(f"{n}. {list_label(a, speaker, me)}" for n, a in numbered)
            return f"<agir> {me}, à cet instant :\n{lines}", numbered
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
            return out["tokens"]
        raise RuntimeError("tokenisation des messages impossible :\n" + "\n".join(errors))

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

    def generate(self, ids: list[int], samples: int) -> list[dict]:
        out = self.client.request("POST", "/generate", {
            "input_ids": [ids] * samples,
            "sampling_params": {
                "max_new_tokens": 150, "temperature": 0.8, "top_p": 0.95,
                "regex": ALLOWED_REGEX,
            },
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


def run_agir(runner: Runner, point: TestPoint, report: list[str], raw: list, prompts: dict):
    for me in point.participants:
        for instant in point.instants:
            report.append(f"- **{me}, {instant.label}**")
            actions = actions_for(instant, me)
            for variant in AGIR_VARIANTS:
                tail, numbered = agir_tail(me, actions, instant.speaker, variant)
                ids = runner.tokenize_chat(
                    system_text(variant), user_text(me, instant.lines, tail), None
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


def run_parler(runner: Runner, point: TestPoint, samples: int, report: list[str], raw: list,
               prompts: dict):
    me = point.participants[0]
    tag = "<parler>" if point.task == "parler" else "<penser>"
    for variant in PREFILL_VARIANTS:
        start = prefill(point.lines[-1], variant)
        ids = runner.tokenize_chat(
            system_text("liste"), user_text(me, point.lines, f"{tag} {me}"), start
        )
        report.append(f"- **{variant}** — pré-rempli : « {start} »")
        for result in runner.generate(ids, samples):
            finish = result["finish"]
            if isinstance(finish, dict):
                finish = finish.get("type", "?")
            report.append(f"  - {result['text'].strip()!r} *(fin : {finish})*")
            raw.append({"point": point.name, "participant": me, "variant": variant,
                        "prefill": start, **result})
        key = f"{point.task}-{variant}"
        if point.name in ("T8", "T6") and key not in prompts:
            prompts[key] = runner.render(ids)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--samples", type=int, default=3, help="réponses par génération")
    parser.add_argument("--points", default="", help="ex. T1,T8 (tous par défaut)")
    parser.add_argument("--out", default=str(HERE / "results"))
    args = parser.parse_args()

    client = Client(args.url)
    info = client.request("GET", "/model_info")
    model = info.get("model_path", "modele")
    runner = Runner(client)
    wanted = set(args.points.split(",")) if args.points else None

    report = [f"# Qualité de jeu — {model}", "",
              f"{datetime.now():%Y-%m-%d %H:%M}, {args.samples} réponses par génération.", ""]
    raw: list = []
    prompts: dict[str, str] = {}
    for point in POINTS:
        if wanted and point.name not in wanted:
            continue
        print(f"{point.name} ({point.task})…")
        report += [f"## {point.name} — {point.task} — {', '.join(point.participants)}", "",
                   f"Attendu : {point.expected}", ""]
        if point.task == "agir":
            run_agir(runner, point, report, raw, prompts)
        else:
            run_parler(runner, point, args.samples, report, raw, prompts)
        report.append("")

    report += ["## Annexe — prompts rendus par le gabarit du modèle", "",
               f"Mode de tokenisation du pré-remplissage : {runner.template_mode}.", ""]
    for key, text in prompts.items():
        report += [f"### {key}", "", "```", text, "```", ""]

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now():%Y%m%d-%H%M%S}-{re.sub(r'[^A-Za-z0-9.-]+', '_', model)}"
    (out_dir / f"{stem}.md").write_text("\n".join(report), encoding="utf-8")
    (out_dir / f"{stem}.json").write_text(
        json.dumps({"model": info, "results": raw}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Rapport : {out_dir / (stem + '.md')}")


if __name__ == "__main__":
    main()
