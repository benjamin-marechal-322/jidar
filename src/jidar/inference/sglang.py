"""L'adaptateur SGLang du service d'inférence (conception 7.2) : API native,
sans état — un contexte n'est qu'une liste de tokens, envoyée entière à
chaque requête ; le serveur retrouve le préfixe dans son cache.

- `/generate` avec `input_ids` ; une requête groupée pour toutes les fins
  d'un lot, `token_ids_logprob` pour les candidats ; `regex` pour la
  contrainte de caractères ;
- l'annulation coupe la connexion — l'appel revient aussitôt — et envoie
  `/abort_request` pour chaque requête, par son identifiant (`rid`) exact :
  SGLang ignore un identifiant qui n'est pas exact quand il n'a qu'un fil de
  tokenisation, et une annulation arrivée avant sa requête ; elle est donc
  renvoyée quelques fois ;
- la priorité traduit l'échéance (le serveur doit être lancé avec
  `--enable-priority-scheduling --disable-priority-preemption
  --schedule-low-priority-values-first`) ;
- `/tokenize` pour les morceaux et pour découvrir le gabarit de chat.

Bibliothèque standard seulement.
"""

import http.client
import itertools
import json
import math
import os
import socket
import threading
import time
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlparse

from .service import (
    Cancelled,
    CancelToken,
    ChatSkeleton,
    Context,
    Deadline,
    Generation,
    Sampling,
    TokenCache,
    deadline_priority,
)

#: Délais entre deux envois d'une annulation, tant que l'appel n'est pas revenu.
_ABORT_RETRIES = (0.05, 0.2, 1.0)

_SENTINELS = ("§SYSTEME§", "§UTILISATEUR§", "§REPONSE§")


class SGLangError(RuntimeError):
    """Une erreur rapportée par le serveur."""


class SGLangService:
    """Service d'inférence sur un serveur SGLang (API native)."""

    def __init__(
        self, url: str = "http://localhost:30000", timeout: float = 600, priority: bool = True
    ):
        parsed = urlparse(url)
        self._host = parsed.hostname or "localhost"
        self._port = parsed.port or 80
        self._timeout = timeout
        self._priority = priority
        self._tokens = TokenCache(self._tokenize_remote)
        # tokens de fin de tour vus (fin `stop`) ou découverts (gabarit)
        self._stop_ids: set[int] = set()
        self._ids = itertools.count()
        self._tag = f"jidar-{os.getpid()}-{int(time.time())}"

    # --- HTTP -----------------------------------------------------------

    def _connection(self) -> http.client.HTTPConnection:
        return http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)

    def request(self, method: str, path: str, body: dict | None = None) -> Any:
        """Une requête au serveur ; la réponse JSON (ou texte)."""
        return self._exchange(self._connection(), method, path, body)

    def _exchange(
        self,
        conn: http.client.HTTPConnection,
        method: str,
        path: str,
        body: dict | None,
        token: CancelToken | None = None,
    ) -> Any:
        try:
            data = None if body is None else json.dumps(body).encode()
            headers = {"Content-Type": "application/json"} if data else {}
            conn.request(method, path, body=data, headers=headers)
            if token is not None:
                token.check()  # annulé avant que la connexion existe
            response = conn.getresponse()
            payload = response.read()
            if response.status >= 400:
                raise SGLangError(f"{method} {path} : HTTP {response.status} : {payload[:300]!r}")
            try:
                return json.loads(payload) if payload else None
            except json.JSONDecodeError:
                return payload.decode(errors="replace")
        finally:
            conn.close()

    def server_info(self) -> dict:
        return self.request("GET", "/server_info")

    def _rid(self) -> str:
        return f"{self._tag}-{next(self._ids)}"

    def _post_generate(self, body: dict, rids: list[str], token: CancelToken) -> Any:
        """`/generate`, interrompue par le jeton : la connexion est coupée (l'appel
        revient aussitôt) et chaque requête est annulée par son identifiant
        exact, l'annulation renvoyée quelques fois (elle a pu précéder la
        requête)."""
        conn = self._connection()

        def abort() -> None:
            for delay in (0.0, *_ABORT_RETRIES):
                time.sleep(delay)
                for rid in rids:
                    try:
                        self.request("POST", "/abort_request", {"rid": rid})
                    except (OSError, http.client.HTTPException, SGLangError):
                        pass

        def on_cancel() -> None:
            sock = conn.sock
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            threading.Thread(target=abort, daemon=True).start()

        with token.watch(on_cancel):
            try:
                return self._exchange(conn, "POST", "/generate", body, token)
            except (OSError, http.client.HTTPException, SGLangError):
                if token.cancelled:
                    raise Cancelled() from None
                raise

    def _priority_field(self, deadline: Deadline) -> dict:
        return {"priority": deadline_priority(deadline)} if self._priority else {}

    # --- tokens -----------------------------------------------------------

    def _tokenize_remote(self, text: str) -> list[int]:
        out = self.request("POST", "/tokenize", {"prompt": text, "add_special_tokens": False})
        return list(out["tokens"])

    def tokenize(self, text: str) -> list[int]:
        return self._tokens(text)

    def detokenize(self, tokens: Sequence[int]) -> str:
        out = self.request(
            "POST", "/detokenize", {"tokens": list(tokens), "skip_special_tokens": False}
        )
        return out["text"] if isinstance(out, dict) else str(out)

    def _render(self, messages: list[dict], options: dict[str, Any], **flags: Any) -> list[int]:
        body = {"messages": messages, "chat_template_kwargs": options, **flags}
        return list(self.request("POST", "/tokenize", body)["tokens"])

    def chat_skeleton(self, options: dict[str, Any]) -> ChatSkeleton:
        """Découvre le gabarit de chat : rend une conversation factice dont les
        messages sont des marqueurs, puis la découpe autour d'eux."""
        system, user, reply = _SENTINELS
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        opening = self.detokenize(self._render(messages, options, add_generation_prompt=True))
        answered = self.detokenize(
            self._render(
                [*messages, {"role": "assistant", "content": reply}],
                options,
                add_generation_prompt=False,
            )
        )
        for text, marks in ((opening, (system, user)), (answered, (reply,))):
            for mark in marks:
                if text.count(mark) != 1:
                    raise SGLangError(f"gabarit de chat : marqueur {mark} mal placé : {text!r}")
        before_system, rest = opening.split(system)
        system_to_user, user_to_assistant = rest.split(user)
        end_of_turn = answered.split(reply)[1]
        if end_of_turn:
            self._stop_ids.add(self.tokenize(end_of_turn)[0])
        return ChatSkeleton(
            before_system=before_system,
            system_to_user=system_to_user,
            user_to_assistant=user_to_assistant,
            end_of_turn=end_of_turn,
        )

    def check_skeleton(
        self, options: dict[str, Any], system: str = "Consignes.", user: str = "Bonjour."
    ) -> tuple[list[int], list[int]]:
        """Diagnostic : les tokens d'une conversation rendue par le serveur, et
        les mêmes assemblés morceau par morceau d'après le gabarit découvert ;
        ils doivent être égaux."""
        skeleton = self.chat_skeleton(options)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        server = self._render(messages, options, add_generation_prompt=True)
        pieces = [skeleton.before_system, system, skeleton.system_to_user, user,
                  skeleton.user_to_assistant]
        return server, [t for piece in pieces for t in self.tokenize(piece)]

    # --- contextes ----------------------------------------------------------

    def context(self, tokens: Sequence[int]) -> Context:
        return Context(tuple(tokens))

    def release(self, context: Context) -> None:
        pass  # sans état : rien à libérer côté serveur

    # --- opérations ---------------------------------------------------------

    def score(
        self,
        context: Context,
        branches: Sequence[Sequence[int]],
        candidates: Sequence[int],
        deadline: Deadline,
        token: CancelToken,
    ) -> list[dict[int, float]]:
        rids = [self._rid() for _ in branches]
        body = {
            "input_ids": [[*context.tokens, *branch] for branch in branches],
            "sampling_params": {"max_new_tokens": 1, "temperature": 0.0},
            "return_logprob": True,
            "token_ids_logprob": list(candidates),
            "rid": rids,
            **self._priority_field(deadline),
        }
        out = self._post_generate(body, rids, token)
        results = out if isinstance(out, list) else [out]
        scores = []
        for result in results:
            meta = result["meta_info"]
            reason = meta.get("finish_reason") or {}
            items = (meta.get("output_token_ids_logprobs") or [None])[0]
            if (isinstance(reason, dict) and reason.get("type") == "abort") or items is None:
                token.check()
                raise SGLangError(f"évaluation interrompue par le serveur : {reason}")
            probabilities = {c: 0.0 for c in candidates}
            for item in items:
                logprob, token_id = item[0], item[1]
                if logprob is not None and token_id in probabilities:
                    probabilities[token_id] = math.exp(logprob)
            scores.append(probabilities)
        return scores

    def generate(
        self,
        context: Context,
        suffix: Sequence[int],
        max_tokens: int,
        sampling: Sampling,
        constraint: str | None,
        deadline: Deadline,
        token: CancelToken,
    ) -> Generation:
        params: dict[str, Any] = {"max_new_tokens": max_tokens, "temperature": sampling.temperature}
        if sampling.top_k is not None:
            params["top_k"] = sampling.top_k
        if sampling.top_p is not None:
            params["top_p"] = sampling.top_p
        if constraint is not None:
            params["regex"] = constraint
        rid = self._rid()
        body = {
            "input_ids": [*context.tokens, *suffix],
            "sampling_params": params,
            "rid": rid,
            **self._priority_field(deadline),
        }
        out = self._post_generate(body, [rid], token)
        reason = out["meta_info"].get("finish_reason") or {}
        kind = reason.get("type") if isinstance(reason, dict) else str(reason)
        if kind == "abort":
            token.check()
            raise SGLangError(f"génération interrompue par le serveur : {reason}")
        tokens = list(out.get("output_ids") or [])
        matched = reason.get("matched") if isinstance(reason, dict) else None
        if kind == "stop" and isinstance(matched, int):
            self._stop_ids.add(matched)
        # une fin de tour sur le dernier token permis peut être rapportée en
        # fin `length` selon la version du serveur
        end_of_turn = kind == "stop" or bool(tokens and tokens[-1] in self._stop_ids)
        if end_of_turn and tokens and tokens[-1] in (matched, *self._stop_ids):
            tokens.pop()
        return Generation(out.get("text", ""), tuple(tokens), end_of_turn)
