"""Vérifie ce que l'adaptateur SGLang suppose du serveur (voir le README).

Usage : `python exps/sglang_verifs/verifs.py [--url http://localhost:30000]`.
"""

import argparse
import http.client
import json
import math
import sys
import threading
import time
import tomllib
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
SHEET = ROOT / "data" / "modeles" / "gemma-4-26b-a4b.toml"


class Client:
    def __init__(self, url: str) -> None:
        parsed = urlparse(url)
        self.host, self.port = parsed.hostname or "localhost", parsed.port or 80

    def request(self, method: str, path: str, body: dict | None = None):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=600)
        try:
            data = None if body is None else json.dumps(body).encode()
            conn.request(method, path, body=data,
                         headers={"Content-Type": "application/json"} if data else {})
            response = conn.getresponse()
            payload = response.read()
            if response.status >= 400:
                raise RuntimeError(f"{method} {path} : HTTP {response.status} : {payload[:300]!r}")
            try:
                return json.loads(payload) if payload else None
            except json.JSONDecodeError:
                return payload.decode(errors="replace")
        finally:
            conn.close()

    def tokenize(self, text: str) -> list[int]:
        return self.request("POST", "/tokenize", {"prompt": text, "add_special_tokens": False})[
            "tokens"]

    def detokenize(self, tokens: list[int], skip: bool) -> str:
        out = self.request("POST", "/detokenize", {"tokens": tokens, "skip_special_tokens": skip})
        return out["text"] if isinstance(out, dict) else str(out)

    def render(self, messages: list[dict], prompt: bool) -> list[int]:
        body = {"messages": messages, "chat_template_kwargs": {"enable_thinking": False},
                "add_generation_prompt": prompt}
        return self.request("POST", "/tokenize", body)["tokens"]

    def generate(self, ids, params: dict, **extra):
        return self.request("POST", "/generate",
                            {"input_ids": ids, "sampling_params": params, **extra})


def section(title: str) -> None:
    print(f"\n=== {title}", flush=True)


def find_keys(value, pattern: str, path: str = ""):
    """Les clés (imbriquées) qui contiennent `pattern`, avec leur valeur."""
    found = []
    if isinstance(value, dict):
        for key, item in value.items():
            here = f"{path}.{key}" if path else str(key)
            if pattern in str(key).lower():
                found.append((here, item))
            found.extend(find_keys(item, pattern, here))
    elif isinstance(value, list):
        for i, item in enumerate(value[:50]):
            found.extend(find_keys(item, pattern, f"{path}[{i}]"))
    return found


def check(name: str, function) -> None:
    section(name)
    try:
        function()
    except Exception as error:  # une vérification ratée n'arrête pas les autres
        print(f"ÉCHEC : {type(error).__name__} : {error}")


def summary(out: dict) -> str:
    meta = out.get("meta_info", {})
    ids = out.get("output_ids") or []
    return (f"fin={meta.get('finish_reason')} ; {len(ids)} tokens ; derniers={ids[-4:]} ; "
            f"texte={out.get('text', '')!r}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # journal du relais sous Windows
    client = Client(args.url)
    sheet = tomllib.loads(SHEET.read_text(encoding="utf-8"))
    constraint = sheet["tirage"]["contrainte"]
    question = [{"role": "user", "content": "Présente-toi en une phrase courte, en français."}]
    prompt = client.render(question, True)
    special = {}

    def info():
        for path in ("/server_info", "/get_model_info", "/model_info"):
            try:
                out = client.request("GET", path)
            except Exception as error:
                print(f"{path} : {error}")
                continue
            keys = find_keys(out, "eos") + find_keys(out, "stop")
            print(f"{path} : clés eos/stop : {keys[:20] if keys else 'aucune'}")
            if path != "/server_info":
                print(f"  contenu : {json.dumps(out, default=str)[:1500]}")
    check("1. Tokens d'arrêt exposés", info)

    def specials():
        for text in ("<turn|>", "<|turn>", "<end_of_turn>", "<eos>", "<start_of_turn>",
                     "Bonjour"):
            ids = client.tokenize(text)
            special[text] = ids
            kept = client.detokenize(ids, skip=False)
            skipped = client.detokenize(ids, skip=True)
            print(f"{text!r} → {ids} ; sans sauter : {kept!r} ; en sautant : {skipped!r}")
    check("2. Tokens spéciaux", specials)

    def template():
        messages = [{"role": "system", "content": "§S§"}, {"role": "user", "content": "§U§"},
                    {"role": "assistant", "content": "§R§"}]
        text = client.detokenize(client.render(messages, False), skip=False)
        end = text.split("§R§", 1)[1]
        print(f"rendu : {text!r}")
        print(f"fin de tour après la réponse : {end!r} → tokens {client.tokenize(end)}")
    check("3. Gabarit", template)

    natural = {}

    def stopping():
        free = client.generate(prompt, {"max_new_tokens": 60, "temperature": 0.0})
        print(f"libre : {summary(free)}")
        constrained = client.generate(
            prompt, {"max_new_tokens": 60, "temperature": 0.0, "regex": " " + constraint})
        print(f"sous contrainte : {summary(constrained)}")
        natural["free"], natural["constrained"] = free, constrained
    check("4. Arrêt", stopping)

    def last_token():
        for label, regex in (("libre", None), ("sous contrainte", " " + constraint)):
            first = natural["free" if regex is None else "constrained"]
            count = len(first.get("output_ids") or [])
            params = {"max_new_tokens": count, "temperature": 0.0}
            if regex:
                params["regex"] = regex
            again = client.generate(prompt, params)
            print(f"{label}, {count} tokens permis : {summary(again)}")
            exact = {"max_new_tokens": count - 1, "temperature": 0.0, **(
                {"regex": regex} if regex else {})}
            print(f"{label}, {count - 1} tokens permis : {summary(client.generate(prompt, exact))}")
    check("5. Fin de tour sur le dernier token permis", last_token)

    def stop_ids():
        comma = client.tokenize(",")
        print(f"virgule → {comma}")
        long_question = [{"role": "user", "content":
                          "Décris une taverne en trois phrases, avec des virgules."}]
        ids = client.render(long_question, True)
        for label, regex in (("libre", None), ("sous contrainte", " " + constraint)):
            params = {"max_new_tokens": 80, "temperature": 0.0, "stop_token_ids": comma}
            if regex:
                params["regex"] = regex
            print(f"{label}, arrêt sur la virgule : {summary(client.generate(ids, params))}")
        # la probabilité d'un token spécial ajouté comme arrêt, à la fin d'une réponse
        answered = client.render(question, True) + client.tokenize("Je suis Gemma.")
        start, end = special["<|turn>"][0], special["<turn|>"][0]
        # contrainte sans espace de tête : la réponse peut s'arrêter tout de suite
        for label, regex in (("libre", None), ("sous contrainte", constraint)):
            params = {"max_new_tokens": 1, "temperature": 0.0, "stop_token_ids": [start]}
            if regex:
                params["regex"] = regex
            out = client.generate(answered, params, return_logprob=True,
                                  token_ids_logprob=[end, start])
            items = (out["meta_info"].get("output_token_ids_logprobs") or [[]])[0]
            print(f"{label} : log-probabilités (fin de tour, début de tour ajouté en arrêt) : "
                  f"{items} ; produit : {out.get('output_ids')}")
    check("6. stop_token_ids d'une requête", stop_ids)

    def grouped_priority():
        out = client.generate([prompt, prompt], {"max_new_tokens": 1, "temperature": 0.0},
                              priority=5, return_logprob=True)
        print(f"requête groupée avec priorité : acceptée, {len(out)} résultats")
    check("7. Priorité sur une requête groupée", grouped_priority)

    def temperatures():
        digits = [client.tokenize(str(d))[0] for d in range(1, 6)]
        print(f"chiffres → {digits}")
        question_digits = [{"role": "user", "content":
                            "Choisis un chiffre entre 1 et 5. Réponds par un seul chiffre."}]
        ids = client.render(question_digits, True)
        for temperature in (0.0, 1.0, 0.5, 2.0, 1e-5, 0.0, 1.0):
            out = client.generate(ids, {"max_new_tokens": 1, "temperature": temperature},
                                  return_logprob=True, token_ids_logprob=digits)
            items = (out["meta_info"].get("output_token_ids_logprobs") or [[]])[0]
            probs = {item[1]: f"{math.exp(item[0]):.3g}" for item in items if item[0] is not None}
            print(f"température {temperature} : {probs} ; produit : {out.get('output_ids')}")
    check("8. Probabilités selon la température", temperatures)

    def early_abort():
        rid = f"verifs-{int(time.time())}-precoce"
        client.request("POST", "/abort_request", {"rid": rid})
        time.sleep(0.2)
        start = time.monotonic()
        out = client.generate(prompt, {"max_new_tokens": 200, "temperature": 0.0,
                                       "ignore_eos": True}, rid=rid)
        print(f"annulation envoyée avant : {summary(out)[:120]} ; "
              f"{time.monotonic() - start:.2f} s")
        # annulation juste après l'envoi
        rid2 = rid + "-apres"
        result = {}

        def run():
            result["out"] = client.generate(prompt, {"max_new_tokens": 400, "temperature": 0.0,
                                                     "ignore_eos": True}, rid=rid2)
        thread = threading.Thread(target=run)
        start = time.monotonic()
        thread.start()
        time.sleep(0.3)
        client.request("POST", "/abort_request", {"rid": rid2})
        thread.join()
        print(f"annulation après 0,3 s : {summary(result['out'])[:120]} ; "
              f"{time.monotonic() - start:.2f} s")
    check("9. Annulation arrivée avant sa requête", early_abort)

    def cost():
        filler = " ".join(["La taverne est pleine de monde ce soir."] * 220)
        context = client.render([{"role": "user", "content": filler}], True)
        print(f"contexte : {len(context)} tokens")
        client.generate(context, {"max_new_tokens": 1, "temperature": 0.0})  # mise en cache
        for _ in range(3):
            start = time.monotonic()
            client.generate([context], {"max_new_tokens": 1, "temperature": 0.0},
                            return_logprob=True, token_ids_logprob=[1, 2, 3])
            score = time.monotonic() - start
            start = time.monotonic()
            client.generate(context, {"max_new_tokens": 16, "temperature": 1.0, "top_k": 64,
                                      "regex": " " + constraint})
            generation = time.monotonic() - start
            print(f"évaluation à une fin : {score * 1000:.0f} ms ; génération de 16 tokens : "
                  f"{generation * 1000:.0f} ms")
    check("10. Coût d'une demande avant la génération", cost)


if __name__ == "__main__":
    main()
