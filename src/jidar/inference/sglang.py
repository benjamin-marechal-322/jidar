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
- `/tokenize` pour les morceaux et pour découvrir le gabarit de chat ; le
  début d'une réponse est le prompt de génération, prolongé de la suite que
  déclare la fiche s'il y en a une (Muse Glimmer : ` to=user<|message|>`, sans
  quoi le modèle choisit de raisonner d'abord), après vérification que le
  gabarit l'écrit ainsi devant une réponse ;
- la fin de tour : le token spécial du texte qui suit une réponse dans le
  gabarit (ou celui que déclare la fiche), dont on vérifie qu'il termine une
  génération contrainte — SGLang ne s'arrête que sur les tokens de fin du
  modèle, et une contrainte interdit tout autre token spécial
  (`exps/sglang_verifs/`).

Les requêtes simples (tokeniser, détokeniser, annuler, s'informer) passent
par une connexion gardée ouverte, une par fil (HTTP/1.1 keep-alive) ; une
connexion par requête en ouvrirait plus d'une centaine par seconde pendant
une partie enregistrée, et sous Windows, derrière le relais de ports de
Docker, elles finissent coupées au bout d'une ou deux minutes (30 novembre
2026 : `ConnectionResetError` côté client, serveur en pleine forme,
`exps/limites_sglang/`). Les générations, qu'on annule en coupant leur
connexion, gardent chacune la sienne.

Une réponse inattendue du serveur lève `SGLangError`, un serveur
injoignable (connexion refusée ou coupée avant la réponse) lève
`ServerUnreachable`, sa sous-classe. Bibliothèque standard seulement.
"""

import http.client
import itertools
import json
import math
import os
import re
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

#: Délais entre deux renvois d'une annulation : la requête a pu arriver au
#: serveur après le premier envoi, qu'il aurait alors ignoré.
_ABORT_RETRIES = (0.05, 0.2, 1.0)
#: Une connexion gardée qui n'a pas servi depuis plus longtemps n'est pas
#: reprise : uvicorn, le serveur HTTP de SGLang, ferme les siennes après 5 s.
_KEEPALIVE_REUSE = 2.0

_SENTINELS = ("§SYSTEME§", "§UTILISATEUR§", "§REPONSE§")
#: Le message de l'utilisateur qui suit la réponse, pour un gabarit qui refuse
#: de rendre une conversation finie par une réponse (Mistral).
_NEXT_SENTINEL = "§SUITE§"

#: La conversation et la contrainte de la vérification du token de fin de
#: tour : une réponse complète, puis une contrainte qui admet la fin aussitôt.
_CHECK_MESSAGES = [{"role": "system", "content": "Consignes."},
                   {"role": "user", "content": "Bonjour."}]
_CHECK_ANSWER = "Bonjour"
_CHECK_CONSTRAINT = "[a-z]*"

#: En deçà, une log-probabilité est celle d'un token interdit par la contrainte
#: (SGLang rend alors le plus petit flottant, environ -3,4e38).
_MASKED_LOGPROB = -1e30

#: Une log-probabilité au-delà de 0 (une probabilité au-delà de 1) n'est admise
#: que dans cette marge d'arrondi.
_LOGPROB_SLACK = 1e-4


def _written_opening(answered: str, sentinels: tuple[str, str, str]) -> str:
    """Ce que le gabarit écrit entre le message de l'utilisateur et une réponse
    écrite ; `SGLangError` si un marqueur n'y apparaît pas une fois et une
    seule."""
    for mark in sentinels:
        if answered.count(mark) != 1:
            raise SGLangError(f"gabarit de chat : marqueur {mark} mal placé : {answered!r}")
    _, user, reply = sentinels
    if answered.index(user) > answered.index(reply):
        raise SGLangError(f"gabarit de chat : marqueur {reply} mal placé : {answered!r}")
    return answered.split(user)[1].split(reply)[0]


class _Connection(http.client.HTTPConnection):
    """Une connexion sans l'algorithme de Nagle (`TCP_NODELAY`), que toutes
    les versions de Python ne règlent pas : sur une connexion gardée, une
    requête dont l'en-tête et le corps partent en deux paquets attendrait
    l'accusé de réception du premier, que Linux retarde de 40 ms. Une
    connexion gardée a coûté 44 ms par détokenisation le 30 novembre 2026 ;
    la cause est à confirmer (`exps/limites_sglang/connexions.py`)."""

    def connect(self) -> None:
        super().connect()
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)


class SGLangError(RuntimeError):
    """Une erreur du serveur : rapportée par lui, réponse inattendue, ou
    serveur injoignable (`ServerUnreachable`)."""


class ServerUnreachable(SGLangError):
    """Le serveur n'a pas pu être atteint : connexion refusée, ou coupée
    avant la réponse — il est mort, ou l'écoute n'est plus la sienne."""


def _field(value: Any, key: str | int, what: str) -> Any:
    """`value[key]`, ou `SGLangError` qui montre la réponse reçue."""
    try:
        return value[key]
    except (KeyError, IndexError, TypeError):
        raise SGLangError(f"réponse inattendue du serveur ({what}) : {value!r:.300}") from None


def _meta(result: Any, what: str) -> dict:
    """Le `meta_info` d'un résultat de `/generate`."""
    meta = _field(result, "meta_info", what)
    if not isinstance(meta, dict):
        raise SGLangError(f"réponse inattendue du serveur ({what}) : {result!r:.300}")
    return meta


def _unexpected(what: str, value: Any) -> SGLangError:
    return SGLangError(f"réponse inattendue du serveur ({what}) : {value!r:.300}")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _logprobs(meta: dict, what: str) -> dict[int, float | None]:
    """Les log-probabilités des tokens demandés (`token_ids_logprob`) au
    premier token produit ; `None` pour un token sans probabilité."""
    items = _field(_field(meta, "output_token_ids_logprobs", what), 0, what)
    if not isinstance(items, list):
        raise _unexpected(what, meta)
    logprobs: dict[int, float | None] = {}
    for item in items:
        logprob, token_id = _field(item, 0, what), _field(item, 1, what)
        valid = logprob is None or (
            _is_number(logprob) and math.isfinite(logprob) and logprob <= _LOGPROB_SLACK
        )
        if not valid or type(token_id) is not int:
            raise _unexpected(what, meta)
        logprobs[token_id] = logprob
    return logprobs


def _top_logprobs(meta: dict, what: str) -> dict[int, float]:
    """Les log-probabilités des tokens les plus probables au premier token
    produit (`top_logprobs_num`) ; un token sans probabilité est omis."""
    items = _field(_field(meta, "output_top_logprobs", what), 0, what)
    if not isinstance(items, list):
        raise _unexpected(what, meta)
    logprobs: dict[int, float] = {}
    for item in items:
        logprob, token_id = _field(item, 0, what), _field(item, 1, what)
        valid = logprob is None or (
            _is_number(logprob) and math.isfinite(logprob) and logprob <= _LOGPROB_SLACK
        )
        if not valid or type(token_id) is not int:
            raise _unexpected(what, meta)
        if logprob is not None:
            logprobs[token_id] = logprob
    return logprobs


def _finish(meta: dict, what: str) -> tuple[str | None, Any]:
    """La fin rapportée d'un résultat : son espèce (`stop`, `length`, `abort`…)
    et le token rencontré (`matched`) ; `(None, None)` si le serveur n'en
    rapporte pas."""
    match meta.get("finish_reason"):
        case None:
            return None, None
        case str() as kind:
            return kind, None
        case {"type": str() as kind, **rest}:
            return kind, rest.get("matched")
        case _:
            raise _unexpected(what, meta)


class SGLangService:
    """Service d'inférence sur un serveur SGLang (API native)."""

    def __init__(
        self,
        url: str = "http://localhost:30000",
        timeout: float = 600,
        priority: bool = True,
        top_logprobs: int = 0,
    ):
        """`url` : `http://hôte[:port]`, sans chemin ; `ValueError` sinon.
        `top_logprobs` : combien des tokens les plus probables `score` rend
        en plus des candidats (pour l'enregistrement d'une partie,
        conception 8)."""
        if top_logprobs < 0:
            raise ValueError(f"top_logprobs négatif : {top_logprobs}")
        parsed = urlparse(url)
        try:
            port = parsed.port
        except ValueError:
            port = 0  # hors de 0-65535 : refusé ci-dessous
        address = parsed.netloc.rsplit("@", 1)[-1]
        port_written = ":" in address and not address.endswith("]")  # « [::1] » : sans port
        if (
            parsed.scheme != "http"
            or not parsed.hostname
            or parsed.path not in ("", "/")
            or parsed.params
            or parsed.query
            or parsed.fragment
            or "@" in parsed.netloc
            or any(c in url for c in "?#; ")
            or (port_written and not (port and 0 < port < 65536))
        ):
            raise ValueError(f"URL du serveur : http://hôte[:port] attendu : {url!r}")
        self._host = parsed.hostname
        self._port = port or 80
        self._timeout = timeout
        self._priority = priority
        self._top_logprobs = top_logprobs
        self._tokens = TokenCache(self._tokenize_remote)
        #: les tokens spéciaux du gabarit que le serveur ne reconnaît pas écrits
        #: en texte (Mistral), et l'expression qui les trouve (`tokenize`)
        self._specials: dict[str, int] = {}
        self._special_pattern: re.Pattern | None = None
        #: les tokens de fin de tour, découverts avec le gabarit (`chat_skeleton`),
        #: un par fiche si plusieurs fiches partagent le service ; remplacé, jamais
        #: modifié en place : `generate` le lit depuis d'autres fils
        self._end_ids: frozenset[int] = frozenset()
        self._ids = itertools.count()
        self._tag = f"jidar-{os.getpid()}-{int(time.time())}"
        #: la connexion gardée de chaque fil, et quand elle a servi
        self._kept = threading.local()

    # --- HTTP -----------------------------------------------------------

    def _connection(self) -> http.client.HTTPConnection:
        return _Connection(self._host, self._port, timeout=self._timeout)

    def _kept_connection(self) -> tuple[http.client.HTTPConnection, bool]:
        """La connexion gardée du fil, si elle a servi récemment, et True ;
        sinon une neuve, et False."""
        held = getattr(self._kept, "conn", None)
        self._kept.conn = None
        if held is not None:
            conn, used = held
            if time.monotonic() - used < _KEEPALIVE_REUSE:
                return conn, True
            conn.close()
        return self._connection(), False

    def request(self, method: str, path: str, body: dict | None = None) -> Any:
        """Une requête au serveur, sur la connexion gardée du fil ; sa réponse
        JSON (`None` si vide). Ces requêtes se rejouent sans dommage : une
        connexion gardée que le serveur a fermée entre-temps est remplacée,
        et la requête renvoyée une fois."""
        conn, reused = self._kept_connection()
        try:
            return self._exchange(conn, method, path, body, keep=True)
        except ServerUnreachable:
            if not reused:
                raise
        return self._exchange(self._connection(), method, path, body, keep=True)

    def _exchange(
        self,
        conn: http.client.HTTPConnection,
        method: str,
        path: str,
        body: dict | None,
        token: CancelToken | None = None,
        keep: bool = False,
    ) -> Any:
        """Une requête sur `conn`, fermée ensuite — sauf si `keep` et que
        l'échange s'est fait en entier sur une connexion que le serveur garde
        ouverte : elle devient la connexion gardée du fil."""
        response = None
        try:
            data = None if body is None else json.dumps(body).encode()
            headers = {"Content-Type": "application/json"} if data else {}
            try:
                conn.request(method, path, body=data, headers=headers)
                if token is not None:
                    token.check()  # annulé avant que la connexion existe
                answer = conn.getresponse()
                payload = answer.read()
                response = answer
            except (OSError, http.client.HTTPException) as error:
                raise ServerUnreachable(
                    f"{method} {path} : serveur injoignable ou réponse coupée : {error!r}"
                ) from error
            if response.status >= 400:
                raise SGLangError(f"{method} {path} : HTTP {response.status} : {payload[:300]!r}")
            try:
                return json.loads(payload) if payload else None
            except json.JSONDecodeError:
                raise SGLangError(
                    f"{method} {path} : réponse qui n'est pas du JSON : {payload[:300]!r}"
                ) from None
        finally:
            if keep and response is not None and not response.will_close:
                self._kept.conn = (conn, time.monotonic())
            else:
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
                    except SGLangError:
                        pass  # au mieux : l'appel, lui, est déjà revenu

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
            except SGLangError:
                if token.cancelled:
                    raise Cancelled() from None
                raise

    def _priority_field(self, deadline: Deadline) -> dict:
        return {"priority": deadline_priority(deadline)} if self._priority else {}

    # --- tokens -----------------------------------------------------------

    def _tokenize_remote(self, text: str) -> list[int]:
        out = self.request("POST", "/tokenize", {"prompt": text, "add_special_tokens": False})
        return list(_field(out, "tokens", "/tokenize"))

    def tokenize(self, text: str) -> list[int]:
        """Les tokens d'un texte. Les tokens spéciaux du gabarit que le serveur
        ne reconnaît pas en texte (`_learn_specials`) sont posés d'après leur
        écriture, le reste tokenisé entre eux : un token spécial étant
        indivisible, c'est la tokenisation du texte entier."""
        if self._special_pattern is None or not self._special_pattern.search(text):
            return self._tokens(text)
        tokens: list[int] = []
        position = 0
        for match in self._special_pattern.finditer(text):
            if match.start() > position:
                tokens += self._tokens(text[position:match.start()])
            tokens.append(self._specials[match.group()])
            position = match.end()
        if position < len(text):
            tokens += self._tokens(text[position:])
        return tokens

    def _learn_specials(self, rendered: Sequence[int]) -> None:
        """Relève les tokens spéciaux d'un rendu du gabarit que la tokenisation
        d'un texte ne reconnaît pas (le texte « </s> » ne redonne pas le token
        </s> chez Mistral)."""
        for token in dict.fromkeys(rendered):
            if self._detokenize([token], skip_special=True) != "":
                continue
            written = self.detokenize([token])
            if written and written not in self._specials and self._tokens(written) != [token]:
                self._specials[written] = token
        if self._specials:
            alternatives = sorted(self._specials, key=len, reverse=True)
            self._special_pattern = re.compile("|".join(re.escape(w) for w in alternatives))

    def detokenize(self, tokens: Sequence[int]) -> str:
        return self._detokenize(tokens, skip_special=False)

    def _detokenize(self, tokens: Sequence[int], skip_special: bool) -> str:
        """Le texte de tokens ; sans les tokens spéciaux si `skip_special`."""
        body = {"tokens": list(tokens), "skip_special_tokens": skip_special}
        out = self.request("POST", "/detokenize", body)
        return out if isinstance(out, str) else _field(out, "text", "/detokenize")

    def _render(self, messages: list[dict], options: dict[str, Any], **flags: Any) -> list[int]:
        body = {"messages": messages, "chat_template_kwargs": options, **flags}
        return list(_field(self.request("POST", "/tokenize", body), "tokens", "/tokenize"))

    def chat_skeleton(
        self,
        options: dict[str, Any],
        end_token: str | None = None,
        reply_suffix: str | None = None,
    ) -> ChatSkeleton:
        """Le gabarit de chat découvert, et le token de fin de tour établi
        (`_discover`)."""
        return self._discover(options, end_token, reply_suffix)[0]

    def _discover(
        self, options: dict[str, Any], end_token: str | None, reply_suffix: str | None
    ) -> tuple[ChatSkeleton, list[int]]:
        """Découvre le gabarit de chat : rend une conversation factice dont les
        messages sont des marqueurs, puis la découpe autour d'eux.

        Le début de la réponse est le prompt de génération, prolongé de
        `reply_suffix` s'il est donné (fiche) : Muse Glimmer ne met dans ce
        prompt que `<|start|>assistant`, et le destinataire de la réponse
        (` to=user<|message|>`) n'apparaît que devant une réponse écrite. La
        suite doit être exactement ce que le gabarit écrit devant une réponse
        au-delà du prompt de génération, sinon `SGLangError`. Sans suite
        (Gemma 4), le prompt de génération, tel quel.

        Établit aussi le token de fin de tour : `end_token` s'il est donné
        (fiche), sinon le seul token spécial du texte qui suit une réponse ;
        puis vérifie qu'une génération contrainte peut finir sur lui
        (`_check_end_token`).

        Un gabarit qui refuse une conversation finie par une réponse (Mistral :
        HTTP 400) la rend suivie d'un second message de l'utilisateur.

        Rend aussi les tokens de la suite (aucun sans suite)."""
        system, user, reply = _SENTINELS
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        opening_tokens = self._render(messages, options, add_generation_prompt=True)
        answer = [*messages, {"role": "assistant", "content": reply}]
        followed = False
        try:
            answered_tokens = self._render(answer, options, add_generation_prompt=False)
        except SGLangError as error:
            if "HTTP 400" not in str(error):
                raise
            answered_tokens = self._render(
                [*answer, {"role": "user", "content": _NEXT_SENTINEL}], options,
                add_generation_prompt=False,
            )
            followed = True
        self._learn_specials([*opening_tokens, *answered_tokens])
        opening = self.detokenize(opening_tokens)
        answered = self.detokenize(answered_tokens)
        for text, marks in ((opening, (system, user)), (answered, (reply,))):
            for mark in marks:
                if text.count(mark) != 1:
                    raise SGLangError(f"gabarit de chat : marqueur {mark} mal placé : {text!r}")
        before_system, rest = opening.split(system)
        system_to_user, user_to_assistant = rest.split(user)
        extension_tokens: list[int] = []
        if reply_suffix is not None:
            written = _written_opening(answered, _SENTINELS)
            if written != user_to_assistant + reply_suffix:
                raise SGLangError(
                    f"suite d'ouverture {reply_suffix!r} (fiche, `suite_ouverture`) : devant "
                    f"une réponse, le gabarit écrit {written!r} et non le prompt de "
                    f"génération suivi de la suite ({user_to_assistant + reply_suffix!r})"
                )
            user_to_assistant += reply_suffix
            extension_tokens = self.tokenize(reply_suffix)
            # le participant envoie le prompt de génération puis la suite,
            # tokenisés à part : ce doit être le début du rendu d'une réponse
            # écrite, sans soudure de tokens à la jonction
            expected = [*opening_tokens, *extension_tokens]
            if answered_tokens[: len(expected)] != expected:
                raise SGLangError(
                    f"suite d'ouverture {reply_suffix!r} (fiche, `suite_ouverture`) : tokenisée "
                    "à part, elle ne redonne pas les tokens du gabarit devant une réponse "
                    "(soudure à la jonction avec le prompt de génération)"
                )
        segment = self._tokens_between(answered_tokens, reply,
                                       _NEXT_SENTINEL if followed else None)
        if followed:  # sans l'ouverture du tour de l'utilisateur qui suit
            opener = self._tokens_between(opening_tokens, system, user)
            common = 0
            while (common < min(len(segment), len(opener))
                   and segment[len(segment) - 1 - common] == opener[len(opener) - 1 - common]):
                common += 1
            segment = segment[: len(segment) - common]
        end_of_turn = self.detokenize(segment)
        end_id = self._end_token(segment, end_token)
        self._check_end_token(end_id, options, extension_tokens)
        self._end_ids = self._end_ids | {end_id}
        skeleton = ChatSkeleton(
            before_system=before_system,
            system_to_user=system_to_user,
            user_to_assistant=user_to_assistant,
            end_of_turn=end_of_turn,
        )
        return skeleton, extension_tokens

    def _tokens_between(self, tokens: list[int], before: str, after: str | None) -> list[int]:
        """Les tokens d'un rendu qui suivent le texte `before` et précèdent le
        texte `after` (jusqu'au bout sans `after`) : pris dans les tokens, car
        un tokeniseur ne reconnaît pas toujours un token spécial écrit en texte
        (Mistral : « </s> »)."""
        lengths = [len(self.detokenize(tokens[:k])) for k in range(len(tokens) + 1)]
        text = self.detokenize(tokens)
        if text.count(before) != 1 or (after is not None and text.count(after) != 1):
            raise SGLangError(f"gabarit de chat : marqueurs mal placés dans {text!r}")
        end_of_before = text.index(before) + len(before)
        start = next(k for k, n in enumerate(lengths) if n >= end_of_before)
        if after is None:
            return tokens[start:]
        start_of_after = text.index(after)
        stop = max(k for k, n in enumerate(lengths) if n <= start_of_after)
        return tokens[start:max(stop, start)]

    def _end_token(self, end_of_turn: list[int], declared: str | None) -> int:
        """Le token de fin de tour : le token déclaré, ou le seul token spécial
        (que `/detokenize` sans les tokens spéciaux efface) de la fin de tour
        du gabarit — ses tokens rendus."""
        if declared is not None:
            ids = self.tokenize(declared)
            if len(ids) != 1:
                raise SGLangError(f"fin de tour déclarée {declared!r} : {ids}, un token attendu")
            return ids[0]
        special = [t for t in end_of_turn if self._detokenize([t], skip_special=True) == ""]
        if len(special) != 1:
            raise SGLangError(
                f"fin de tour du gabarit {self.detokenize(end_of_turn)!r} : tokens "
                f"{end_of_turn}, dont {len(special)} spéciaux ; un seul attendu, sinon le "
                "déclarer dans la fiche (`fin_de_tour`)"
            )
        return special[0]

    def _check_end_token(
        self, end_id: int, options: dict[str, Any], extension: list[int]
    ) -> None:
        """Vérifie qu'une génération contrainte peut finir sur `end_id` : après
        une réponse complète, sous une contrainte qui admet la fin, sa
        probabilité ne doit pas être nulle. SGLang ne s'arrête que sur les
        tokens de fin du modèle, et la contrainte interdit tout autre token
        spécial, même ajouté comme arrêt à la requête. `extension` : les tokens
        de la suite d'ouverture (aucun sans suite)."""
        prompt = self._render(_CHECK_MESSAGES, options, add_generation_prompt=True)
        body = {
            "input_ids": [*prompt, *extension, *self.tokenize(_CHECK_ANSWER)],
            "sampling_params": {"max_new_tokens": 1, "temperature": 0.0,
                                "regex": _CHECK_CONSTRAINT},
            "return_logprob": True,
            "token_ids_logprob": [end_id],
        }
        what = "vérification de la fin de tour"
        out = self.request("POST", "/generate", body)
        logprob = _logprobs(_meta(out, what), what).get(end_id)
        if logprob is None or not logprob > _MASKED_LOGPROB:
            raise SGLangError(
                f"le token de fin de tour {end_id} ({self.detokenize([end_id])!r}) n'est pas "
                "un token de fin pour le serveur : une génération contrainte ne pourrait pas "
                "finir son tour. L'ajouter aux `eos_token_id` du `generation_config.json` du "
                "modèle servi, ou déclarer dans la fiche (`fin_de_tour`) le token de fin que "
                "le modèle émet."
            )

    def check_skeleton(
        self,
        options: dict[str, Any],
        end_token: str | None = None,
        system: str = "Consignes.",
        user: str = "Bonjour.",
        *,
        reply_suffix: str | None = None,
    ) -> tuple[list[int], list[int]]:
        """Diagnostic : les tokens d'une conversation rendue par le serveur
        (prompt de génération, suivi de la suite d'ouverture s'il y en a une),
        et les mêmes assemblés d'après le gabarit découvert comme le participant
        assemble les siens (conception 7.3) : l'en-tête — jusqu'à la fin du
        message utilisateur — d'un bloc, puis l'ouverture de la réponse ; ils
        doivent être égaux."""
        skeleton, extension = self._discover(options, end_token, reply_suffix)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        server = [*self._render(messages, options, add_generation_prompt=True), *extension]
        head = skeleton.before_system + system + skeleton.system_to_user + user
        return server, [*self.tokenize(head), *self.tokenize(skeleton.user_to_assistant)]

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
        if self._top_logprobs:
            body["top_logprobs_num"] = self._top_logprobs
        out = self._post_generate(body, rids, token)
        results = out if isinstance(out, list) else [out]
        if len(results) != len(branches):
            raise SGLangError(
                f"évaluation : {len(results)} résultats pour {len(branches)} fins : {out!r:.300}"
            )
        scores = []
        for result in results:
            meta = _meta(result, "évaluation")
            if _finish(meta, "évaluation")[0] == "abort":
                token.check()
                raise SGLangError(f"évaluation interrompue par le serveur : {meta}")
            logprobs = _logprobs(meta, "évaluation")
            if any(c not in logprobs for c in candidates):
                raise _unexpected("évaluation : candidat absent", meta)
            score = {
                c: 0.0 if logprobs[c] is None else min(math.exp(logprobs[c]), 1.0)
                for c in candidates
            }
            if self._top_logprobs:
                for t, logprob in _top_logprobs(meta, "évaluation").items():
                    score.setdefault(t, min(math.exp(logprob), 1.0))
            scores.append(score)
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
        """`chat_skeleton` doit avoir été appelé : il établit le token de fin
        de tour ; `SGLangError` sinon."""
        if not self._end_ids:
            raise SGLangError("génération avant `chat_skeleton` : fin de tour inconnue")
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
        what = "génération"
        meta = _meta(out, what)
        kind, matched = _finish(meta, what)
        if kind == "abort":
            token.check()
            raise SGLangError(f"génération interrompue par le serveur : {meta}")
        tokens, text = _field(out, "output_ids", what), _field(out, "text", what)
        if (
            kind is None
            or not isinstance(text, str)
            or not isinstance(tokens, list)
            or not all(isinstance(t, int) and not isinstance(t, bool) for t in tokens)
            or len(tokens) > max_tokens
        ):
            raise _unexpected(what, out)
        # `stop` : le serveur s'est arrêté sur un token de fin du modèle. Une
        # fin de tour sur le dernier token permis peut aussi être rapportée en
        # fin `length`, selon la version du serveur.
        end_ids = self._end_ids
        end_of_turn = kind == "stop" or bool(tokens and tokens[-1] in end_ids)
        if end_of_turn and tokens and tokens[-1] in (matched, *end_ids):
            tokens = tokens[:-1]
        return Generation(text, tuple(tokens), end_of_turn)
