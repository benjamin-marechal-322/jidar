"""Clients minimaux de SGLang (API native) et de vLLM (API OpenAI et ses
extensions), sans dépendance au code de jidar ni à une bibliothèque
extérieure : l'expérience doit pouvoir tourner seule. Les deux offrent la même
interface ; `connect` choisit selon le serveur qui répond."""

import http.client
import json
import re
from urllib.parse import urlparse

# Réglages du serveur qui jouent sur le calcul : affichés et enregistrés avec
# chaque mesure, pour savoir sur quelle configuration elle a tourné.
SETTINGS = (
    "model_path", "version", "quantization", "kv_cache_dtype", "attention_backend",
    "prefill_attention_backend", "decode_attention_backend", "moe_runner_backend",
    "chunked_prefill_size", "page_size", "disable_radix_cache", "swa_full_tokens_ratio",
    "enable_deterministic_inference", "disable_cuda_graph", "sampling_backend",
    "max_running_requests", "context_length",
)


class Server:
    def __init__(self, url: str) -> None:
        parsed = urlparse(url)
        self.host, self.port = parsed.hostname or "localhost", parsed.port or 80
        #: les tokens spéciaux du gabarit que le serveur ne reconnaît pas écrits
        #: en texte (Mistral : « </s> » se découpe en tokens ordinaires), relevés
        #: au premier besoin (`_specials`)
        self._special_tokens: dict[str, int] | None = None
        self._special_pattern: re.Pattern | None = None

    def request(self, method: str, path: str, body: dict | None = None):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=600)
        try:
            data = None if body is None else json.dumps(body).encode()
            headers = {"Content-Type": "application/json"} if data else {}
            conn.request(method, path, body=data, headers=headers)
            response = conn.getresponse()
            payload = response.read()
            if response.status != 200:
                raise RuntimeError(f"{method} {path} : {response.status} {payload[:300]!r}")
            try:
                return json.loads(payload)
            except json.JSONDecodeError:
                return payload.decode(errors="replace")
        finally:
            conn.close()

    def settings(self) -> dict:
        info = self.request("GET", "/server_info")
        return {"serveur": "sglang", **{key: info.get(key) for key in SETTINGS}}

    def _tokenize_raw(self, text: str) -> list[int]:
        out = self.request("POST", "/tokenize", {"prompt": text, "add_special_tokens": False})
        return out["tokens"]

    def _specials(self) -> None:
        """Relève les tokens spéciaux d'un rendu du gabarit que la tokenisation
        d'un texte ne reconnaît pas."""
        self._special_tokens = {}
        rendered = self.render([{"role": "system", "content": "Consignes."},
                                {"role": "user", "content": "Bonjour."}])
        for token in dict.fromkeys(rendered):
            out = self.request("POST", "/detokenize",
                               {"tokens": [token], "skip_special_tokens": True})
            if (out["text"] if isinstance(out, dict) else str(out)) != "":
                continue
            written = self.decode(token)
            if written and self._tokenize_raw(written) != [token]:
                self._special_tokens[written] = token
        if self._special_tokens:
            alternatives = sorted(self._special_tokens, key=len, reverse=True)
            self._special_pattern = re.compile("|".join(re.escape(w) for w in alternatives))

    def tokenize(self, text: str) -> list[int]:
        """Les tokens du texte tel quel : les balises spéciales qu'il contient
        (`<bos>`, `<|turn>`…) deviennent leurs tokens, sans en ajouter d'autres.
        Celles que le serveur ne reconnaît pas dans un texte (Mistral) sont
        posées ici, et le reste tokenisé entre elles."""
        if self._special_tokens is None:
            self._specials()
        if self._special_pattern is None:
            return self._tokenize_raw(text)
        tokens: list[int] = []
        position = 0
        for match in self._special_pattern.finditer(text):
            if match.start() > position:
                tokens += self._tokenize_raw(text[position:match.start()])
            tokens.append(self._special_tokens[match.group()])
            position = match.end()
        if position < len(text):
            tokens += self._tokenize_raw(text[position:])
        return tokens

    def model(self) -> str:
        """Le nom court du modèle servi (dernière partie du chemin)."""
        return str(self.settings().get("model_path")).rstrip("/").split("/")[-1]

    def render(self, messages: list[dict]) -> list[int]:
        """Les tokens d'une conversation, avec le gabarit de chat du modèle et
        l'invite de réponse, sans pensée."""
        body = {"messages": messages, "add_generation_prompt": True,
                "chat_template_kwargs": {"enable_thinking": False}}
        return self.request("POST", "/tokenize", body)["tokens"]

    def detokenize(self, tokens: list[int]) -> str:
        """Le texte des tokens, balises spéciales comprises : le retokeniser
        redonne les mêmes tokens."""
        out = self.request("POST", "/detokenize",
                           {"tokens": tokens, "skip_special_tokens": False})
        return out["text"] if isinstance(out, dict) else str(out)

    def decode(self, token: str | int) -> str:
        out = self.request("POST", "/detokenize",
                           {"tokens": [int(token)], "skip_special_tokens": False})
        return out["text"] if isinstance(out, dict) else str(out)

    def flush(self) -> None:
        """Vide le cache de préfixe ; à ne pas faire pendant qu'une autre
        expérience ou une partie utilise le serveur.

        SGLang 0.5.23 vide bien le cache puis répond 500 quand le module
        d'images d'un modèle multimodal est chargé (Ministral sans
        `--language-model-only` : `LlavaMultimodalProcessor` n'a pas de cache de
        prétraitement à vider). Ce 500 est accepté si une sonde, mise en cache
        juste avant, n'y est plus ensuite."""
        probe = self._tokenize_raw(" sonde du cache, à vider" * 8)
        self.prime(probe)
        try:
            self.request("POST", "/flush_cache")
        except RuntimeError as error:
            if "/flush_cache : 500" not in str(error):
                raise
            cached = self.generate(probe, 1)["meta_info"].get("cached_tokens")
            if cached:
                raise RuntimeError(f"cache non vidé ({cached} tokens de la sonde en cache) "
                                   f"après {error}") from error

    def prime(self, tokens: list[int]) -> None:
        """Calcule et met en cache le préfixe donné, comme une requête de jeu
        qui l'aurait envoyé."""
        self.complete(tokens, max_new_tokens=1)

    def complete(self, tokens: list[int], max_new_tokens: int,
                 temperature: float = 0.0) -> tuple[str, str]:
        """La suite générée (texte, sans balises spéciales) et la raison de
        l'arrêt."""
        out = self.generate(tokens, max_new_tokens, temperature)
        return out["text"], str(out["meta_info"].get("finish_reason"))

    def generate(self, tokens: list[int], max_new_tokens: int = 1, temperature: float = 0.0,
                 **extra) -> dict:
        body = {"input_ids": tokens,
                "sampling_params": {"max_new_tokens": max_new_tokens,
                                    "temperature": temperature},
                **extra}
        return self.request("POST", "/generate", body)

    def next_token(self, tokens: list[int], follow: int | None, top: int) -> dict:
        """La distribution du token qui suit `tokens` (les `top` meilleurs), et
        la log-probabilité du token `follow` (celui du texte), s'il y en a un :
        ce que lit le participant LLM pour décider."""
        extra = {"token_ids_logprob": [follow]} if follow is not None else {}
        out = self.generate(tokens, return_logprob=True, top_logprobs_num=top, **extra)
        meta = out["meta_info"]
        actual = None
        if follow is not None:
            actual = meta["output_token_ids_logprobs"][0][0][0]
        return {"cached": meta.get("cached_tokens"), "actual": actual,
                "top": distribution(meta["output_top_logprobs"][0])}

    def score(self, tokens: list[int], start: int, top: int) -> dict:
        """Les log-probabilités d'entrée : celles des tokens du texte à partir
        de `start` (celle du token effectif et les `top` meilleures à chaque
        position), et la distribution du token qui suivrait le texte.

        Elles servent de contrôle : elles doivent valoir les distributions
        de sortie (`next_token`) aux écarts de calcul près.

        SGLang ne réutilise pas le cache au-delà de `start` quand on demande
        les log-probabilités d'entrée : toutes les variantes calculent donc la
        région mesurée dans la même requête, seul l'état du cache avant
        `start` change."""
        out = self.generate(tokens, return_logprob=True, logprob_start_len=start,
                            top_logprobs_num=top)
        meta = out["meta_info"]
        return {
            "cached": meta.get("cached_tokens"),
            "actual": [entry[0] if entry else None for entry in meta["input_token_logprobs"]],
            "top": [distribution(position) for position in meta["input_top_logprobs"]],
            "next": distribution(meta["output_top_logprobs"][0]),
        }


def distribution(entries) -> dict[str, float] | None:
    """Token -> log-probabilité ; `None` quand SGLang n'en donne pas pour une
    position (la première de la région, notamment)."""
    if entries is None:
        return None
    return {str(entry[1]): entry[0] for entry in entries}


def connect(url: str) -> Server:
    """Le client qui convient au serveur : SGLang si `/server_info` donne
    `model_path`, vLLM sinon (en mode développeur, vLLM répond aussi à
    `/server_info`, autrement)."""
    server = Server(url)
    try:
        info = server.request("GET", "/server_info")
    except RuntimeError:
        return Vllm(url)
    return server if isinstance(info, dict) and "model_path" in info else Vllm(url)


def token_key(key: str) -> str:
    """L'identifiant d'un token rendu par vLLM (`token_id:123` avec
    `return_tokens_as_token_ids`, ou `123`)."""
    return key.removeprefix("token_id:")


class Vllm(Server):
    """vLLM, lancé avec `VLLM_SERVER_DEV_MODE=1` (pour vider le cache) et
    `--enable-prompt-tokens-details` (pour connaître les tokens repris du
    cache). La log-probabilité du token effectif n'est connue que s'il est
    parmi les meilleurs (vLLM ne la donne pas à la demande)."""

    def __init__(self, url: str) -> None:
        super().__init__(url)
        self.name = self.request("GET", "/v1/models")["data"][0]["id"]

    def settings(self) -> dict:
        version = self.request("GET", "/version")
        return {"serveur": "vllm", "model_path": self.name,
                "version": version.get("version") if isinstance(version, dict) else version}

    def model(self) -> str:
        return self.name.rstrip("/").split("/")[-1]

    def tokenize(self, text: str) -> list[int]:
        body = {"model": self.name, "prompt": text, "add_special_tokens": False}
        return self.request("POST", "/tokenize", body)["tokens"]

    def render(self, messages: list[dict]) -> list[int]:
        body = {"model": self.name, "messages": messages, "add_generation_prompt": True,
                "chat_template_kwargs": {"enable_thinking": False}}
        return self.request("POST", "/tokenize", body)["tokens"]

    def detokenize(self, tokens: list[int]) -> str:
        out = self.request("POST", "/detokenize", {"model": self.name, "tokens": tokens})
        return out["prompt"]

    def decode(self, token: str | int) -> str:
        return self.detokenize([int(token)])

    def flush(self) -> None:
        self.request("POST", "/reset_prefix_cache")

    def completion(self, tokens: list[int], max_new_tokens: int, temperature: float,
                   **extra) -> dict:
        body = {"model": self.name, "prompt": tokens, "max_tokens": max_new_tokens,
                "temperature": temperature, **extra}
        return self.request("POST", "/v1/completions", body)

    def generate(self, tokens: list[int], max_new_tokens: int = 1, temperature: float = 0.0,
                 **extra) -> dict:
        raise NotImplementedError("vLLM : passer par complete, next_token ou score")

    def complete(self, tokens: list[int], max_new_tokens: int,
                 temperature: float = 0.0) -> tuple[str, str]:
        choice = self.completion(tokens, max_new_tokens, temperature)["choices"][0]
        return choice["text"], str(choice.get("finish_reason"))

    def cached(self, out: dict) -> int | None:
        details = (out.get("usage") or {}).get("prompt_tokens_details") or {}
        return details.get("cached_tokens")

    def next_token(self, tokens: list[int], follow: int | None, top: int) -> dict:
        out = self.completion(tokens, 1, 0.0, logprobs=top, return_tokens_as_token_ids=True)
        best = out["choices"][0]["logprobs"]["top_logprobs"][0]
        distribution = {token_key(k): lp for k, lp in best.items()}
        actual = distribution.get(str(follow)) if follow is not None else None
        return {"cached": self.cached(out), "actual": actual, "top": distribution}

    def score(self, tokens: list[int], start: int, top: int) -> dict:
        out = self.completion(tokens, 1, 0.0, logprobs=top, prompt_logprobs=top,
                              return_tokens_as_token_ids=True)
        choice = out["choices"][0]
        positions = choice["prompt_logprobs"][start:]
        tops = [None if p is None else {token_key(k): v["logprob"] for k, v in p.items()}
                for p in positions]
        actual = [None if d is None else d.get(str(t))
                  for d, t in zip(tops, tokens[start:])]
        best = choice["logprobs"]["top_logprobs"][0]
        return {"cached": self.cached(out), "actual": actual, "top": tops,
                "next": {token_key(k): lp for k, lp in best.items()}}

