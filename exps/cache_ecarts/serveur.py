"""Client minimal de l'API native de SGLang, sans dépendance au code de jidar
ni à une bibliothèque extérieure : l'expérience doit pouvoir tourner seule."""

import http.client
import json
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
        return {key: info.get(key) for key in SETTINGS}

    def tokenize(self, text: str) -> list[int]:
        """Les tokens du texte tel quel : les balises spéciales qu'il contient
        (`<bos>`, `<|turn>`…) deviennent leurs tokens, sans en ajouter d'autres."""
        out = self.request("POST", "/tokenize", {"prompt": text, "add_special_tokens": False})
        return out["tokens"]

    def decode(self, token: str | int) -> str:
        out = self.request("POST", "/detokenize",
                           {"tokens": [int(token)], "skip_special_tokens": False})
        return out["text"] if isinstance(out, dict) else str(out)

    def flush(self) -> None:
        """Vide le cache de préfixe ; à ne pas faire pendant qu'une autre
        expérience ou une partie utilise le serveur."""
        self.request("POST", "/flush_cache")

    def prime(self, tokens: list[int]) -> None:
        """Calcule et met en cache le préfixe donné, comme une requête de jeu
        qui l'aurait envoyé."""
        self.generate(tokens, max_new_tokens=1)

    def generate(self, tokens: list[int], max_new_tokens: int = 1, temperature: float = 0.0,
                 **extra) -> dict:
        body = {"input_ids": tokens,
                "sampling_params": {"max_new_tokens": max_new_tokens,
                                    "temperature": temperature},
                **extra}
        return self.request("POST", "/generate", body)

    def score(self, tokens: list[int], start: int, top: int) -> dict:
        """Les log-probabilités des tokens du texte à partir de `start` (celle
        du token effectif et les `top` meilleures à chaque position), et la
        distribution du token qui suivrait le texte.

        SGLang ne réutilise pas le cache au-delà de `start` quand on demande
        les log-probabilités d'entrée : toutes les variantes calculent donc la
        région mesurée dans la même requête, seul l'état du cache avant
        `start` change."""
        out = self.generate(tokens, return_logprob=True, logprob_start_len=start,
                            top_logprobs_num=top)
        meta = out["meta_info"]
        return {
            "cached": meta.get("cached_tokens"),
            "actual": [entry[0] for entry in meta["input_token_logprobs"]],
            "top": [{str(entry[1]): entry[0] for entry in position}
                    for position in meta["input_top_logprobs"]],
            "next": {str(entry[1]): entry[0] for entry in meta["output_top_logprobs"][0]},
        }
