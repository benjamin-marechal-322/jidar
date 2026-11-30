"""L'adaptateur SGLang contre un faux serveur HTTP local, qui imite les points
d'entrée utilisés (`/tokenize`, `/detokenize`, `/generate`,
`/abort_request`)."""

import json
import math
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from jidar.inference import (
    Cancelled,
    CancelToken,
    Sampling,
    ServerUnreachable,
    SGLangError,
    SGLangService,
    sglang,
)

VOCAB = ["<d>", "<s>", "</s>", "<u>", "</u>", "<r>", "</r>", "1", "2", "3", " a", " b", " c",
         "§SYSTEME§", "§UTILISATEUR§", "§REPONSE§", "Consignes.", "Bonjour.", "Bonjour",
         "<|r|>", "<m>", "<r> b", "Consignes.</s>", "§SUITE§"]
#: Les tokens spéciaux : `/detokenize` les efface quand on le lui demande.
SPECIAL = {"<d>", "<s>", "</s>", "<u>", "</u>", "<r>", "</r>", "<|r|>", "<m>"}
#: Le token de fin de tour du gabarit par défaut, token de fin du modèle.
END = VOCAB.index("</r>")
#: Le plus petit flottant : la log-probabilité d'un token interdit par la contrainte.
MASKED = -3.4e38


def tokenize(text):
    ids = []
    while text:
        piece = max((v for v in VOCAB if text.startswith(v)), key=len)
        ids.append(VOCAB.index(piece))
        text = text[len(piece):]
    return ids


class AbortFailed(Exception):
    """Une annulation que le faux serveur fait échouer."""


class Refused(Exception):
    """Une requête que le faux serveur refuse (HTTP 400)."""


class Server:
    def __init__(self, keep_alive=False):
        self.requests = []
        #: les connexions vues (port du client), et le nombre de connexions
        #: gardées à fermer en silence après leur prochaine réponse (comme un
        #: serveur qui ferme une connexion inactive)
        self.connections = set()
        self.drop_next = 0
        self.aborted = set()
        self.block = threading.Event()  # ouverte : les requêtes bloquent jusqu'à leur annulation
        self.end_text = "</r>"  # ce que le gabarit met après une réponse
        self.generation_prompt = "<r>"  # ce que le gabarit met pour faire répondre
        self.reply_open = "<r>"  # ce que le gabarit met devant une réponse écrite
        self.ends = {END}  # les tokens de fin du modèle
        #: comme Mistral : refuser de rendre une conversation finie par une réponse
        self.refuse_final_answer = False
        #: comme Mistral : un token spécial écrit dans un texte n'est pas reconnu,
        #: il se découpe en tokens ordinaires (ici, une suite de « 1 »)
        self.specials_unrecognized = False
        #: réponses imposées par point d'entrée : (statut, octets), ou None pour
        #: couper la connexion sans répondre
        self.override = {}
        #: nombre d'annulations à faire échouer (HTTP 500) avant de les accepter
        self.failing_aborts = 0
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1" if keep_alive else "HTTP/1.0"
            disable_nagle_algorithm = True  # comme uvicorn : pas d'attente de 40 ms

            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                server.requests.append((self.path, body))
                server.connections.add(self.client_address[1])
                if self.path in server.override:
                    answer = server.override[self.path]
                    if answer is None:
                        self.close_connection = True
                        return
                    status, data = answer
                else:
                    try:
                        status, data = 200, json.dumps(server.handle(self.path, body)).encode()
                    except AbortFailed:
                        status, data = 500, b"erreur"
                    except Refused as error:
                        status, data = 400, str(error).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:  # le client a coupé la connexion (annulation)
                    pass
                if server.drop_next:
                    server.drop_next -= 1
                    self.close_connection = True  # sans le dire : la suite la trouvera fermée

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def render(self, messages, add_generation_prompt):
        text = "<d>"
        for message in messages:
            match message["role"]:
                case "system":
                    text += f"<s>{message['content']}</s>"
                case "user":
                    text += f"<u>{message['content']}</u>"
                case "assistant":
                    text += f"{self.reply_open}{message['content']}{self.end_text}"
        return text + (self.generation_prompt if add_generation_prompt else "")

    def handle(self, path, body):
        match path:
            case "/tokenize" if "messages" in body:
                if self.refuse_final_answer and body["messages"][-1]["role"] == "assistant":
                    raise Refused("Expected last role User or Tool but got assistant")
                return {"tokens": tokenize(self.render(body["messages"],
                                                       body.get("add_generation_prompt", False)))}
            case "/tokenize":
                prompt = body["prompt"]
                if self.specials_unrecognized:
                    for special in sorted(SPECIAL, key=len, reverse=True):
                        prompt = prompt.replace(special, "1" * len(special))
                return {"tokens": tokenize(prompt)}
            case "/detokenize":
                pieces = [VOCAB[t] for t in body["tokens"]]
                if body["skip_special_tokens"]:
                    pieces = [p for p in pieces if p not in SPECIAL]
                return {"text": "".join(pieces)}
            case "/abort_request":
                if self.failing_aborts:
                    self.failing_aborts -= 1
                    raise AbortFailed()
                self.aborted.add(body["rid"])
                return None
            case "/generate" if isinstance(body["input_ids"][0], list):  # des scores
                if self.block.is_set():
                    self.wait_aborted(body["rid"])
                    return [self.aborted_result() for _ in body["rid"]]
                return [self.score(ids, body) for ids in body["input_ids"]]
            case "/generate" if "regex" in body["sampling_params"] and "rid" not in body:
                return self.check(body)  # vérification de la fin de tour
            case "/generate":
                if self.block.is_set():
                    self.wait_aborted([body["rid"]])
                    return self.aborted_result()
                return self.generate(body)
        raise AssertionError(path)

    def wait_aborted(self, rids):
        while not set(rids) <= self.aborted:
            threading.Event().wait(0.01)

    @staticmethod
    def aborted_result():
        return {"text": "", "output_ids": [], "meta_info": {"finish_reason": {"type": "abort"}}}

    def check(self, body):
        # sous contrainte, seul un token de fin du modèle peut clore la réponse
        items = [[-0.5 if t in self.ends else MASKED, t, None] for t in body["token_ids_logprob"]]
        return {"text": "", "meta_info": {"output_token_ids_logprobs": [items]}}

    def score(self, ids, body):
        # la probabilité de « 1 » dépend du dernier token d'entrée
        p = {10: 0.75, 11: 0.5}.get(ids[-1], 0.1)
        items = [[math.log(p), 7, None], [math.log(1 - p), 8, None], [None, 9, None]]
        meta = {"output_token_ids_logprobs": [items]}
        if "top_logprobs_num" in body:
            # les plus probables : un candidat (déjà évalué), un token hors candidats
            top = [[math.log(p), 7, None], [math.log(0.05), 12, None], [None, 13, None]]
            meta["output_top_logprobs"] = [top[: body["top_logprobs_num"]]]
        return {"text": "1", "meta_info": meta}

    def generate(self, body):
        n = body["sampling_params"]["max_new_tokens"]
        if n >= 3:
            return {"text": " a b", "output_ids": [10, 11, END],
                    "meta_info": {"finish_reason": {"type": "stop", "matched": END}}}
        return {"text": " a b"[: 2 * n], "output_ids": [10, 11][:n],
                "meta_info": {"finish_reason": {"type": "length"}}}

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def server():
    s = Server()
    yield s
    s.close()


def ready(server, **options):
    """Un service dont le gabarit est découvert (ce qui établit la fin de tour)."""
    service = SGLangService(server.url, **options)
    service.chat_skeleton({})
    return service


def generations(server):
    return [body for path, body in server.requests if path == "/generate" and "rid" in body]


def test_tokenize_is_cached(server):
    service = SGLangService(server.url)
    assert service.tokenize(" a b") == [10, 11]
    assert service.tokenize(" a b") == [10, 11]
    assert sum(1 for path, _ in server.requests if path == "/tokenize") == 1


def test_chat_skeleton_is_discovered_around_sentinels(server):
    service = SGLangService(server.url)
    skeleton = service.chat_skeleton({"enable_thinking": False})
    assert (skeleton.before_system, skeleton.system_to_user, skeleton.user_to_assistant,
            skeleton.end_of_turn) == ("<d><s>", "</s><u>", "</u><r>", "</r>")
    rendering = next(body for path, body in server.requests if "messages" in body)
    assert rendering["chat_template_kwargs"] == {"enable_thinking": False}
    tokens_server, tokens_pieces = service.check_skeleton({})
    assert tokens_server == tokens_pieces


def test_the_diagnostic_tokenizes_the_head_in_one_block(server):
    """Le tokeniseur soude ici la fin des consignes au texte du gabarit qui
    suit (`Consignes.</s>`, comme le `.\n\n` de Muse Glimmer) : le diagnostic
    tokenise l'en-tête d'un bloc, comme le participant (conception 7.3), et
    retrouve le rendu du serveur."""
    service = SGLangService(server.url)
    tokens_server, tokens_pieces = service.check_skeleton({})
    assert VOCAB.index("Consignes.</s>") in tokens_server
    assert tokens_server == tokens_pieces


def test_a_template_refusing_a_final_answer_is_discovered_with_a_next_message(server):
    """Comme Mistral : le gabarit refuse une conversation finie par une réponse.
    Elle est rendue suivie d'un message de l'utilisateur ; la fin de tour est ce
    qui les sépare, moins l'ouverture d'un tour de l'utilisateur (« <u> »)."""
    server.refuse_final_answer = True
    service = SGLangService(server.url)
    skeleton = service.chat_skeleton({})
    assert (skeleton.user_to_assistant, skeleton.end_of_turn) == ("</u><r>", "</r>")
    tokens_server, tokens_pieces = service.check_skeleton({})
    assert tokens_server == tokens_pieces


def test_special_tokens_unrecognized_in_text_are_placed_by_the_adapter(server):
    """Comme Mistral, dont le tokeniseur découpe le texte « </s> » en tokens
    ordinaires : l'adaptateur relève les tokens spéciaux du gabarit et les
    pose lui-même, en tokenisant le reste entre eux."""
    server.specials_unrecognized = True
    server.refuse_final_answer = True
    service = SGLangService(server.url)
    service.chat_skeleton({})
    # (sans « Consignes.</s> » ni « <r> b », tokens du double qui enjambent un
    # token spécial, ce qu'aucun vrai tokeniseur ne fait)
    text = "<d><s>Bonjour.</s><u> a b</u><r> c"
    assert service.tokenize(text) == tokenize(text)
    tokens_server, tokens_pieces = service.check_skeleton({}, None, "Bonjour.", "Bonjour.")
    assert tokens_server == tokens_pieces


def test_a_declared_reply_suffix_extends_the_opening(server):
    """Comme Muse Glimmer : le prompt de génération s'arrête sur `<r>`, et le
    gabarit écrit `<r><m>` devant une réponse (`<m>` : ` to=user<|message|>`).
    La fiche déclare la suite `<m>` : elle prolonge l'ouverture, y compris pour
    vérifier la fin de tour et pour le diagnostic."""
    server.reply_open = "<r><m>"
    service = SGLangService(server.url)
    skeleton = service.chat_skeleton({}, reply_suffix="<m>")
    assert skeleton.user_to_assistant == "</u><r><m>"
    (check,) = [b for path, b in server.requests if path == "/generate"]
    assert check["input_ids"][-2:] == [VOCAB.index("<m>"), VOCAB.index("Bonjour")]
    tokens_server, tokens_pieces = service.check_skeleton({}, reply_suffix="<m>")
    assert tokens_server == tokens_pieces
    assert tokens_server[-1] == VOCAB.index("<m>")


def test_without_a_reply_suffix_the_opening_is_the_generation_prompt(server):
    """Sans suite déclarée (Gemma 4), l'ouverture reste le prompt de
    génération, quoi que le gabarit écrive devant une réponse : un
    destinataire, un bloc de pensée vide, ou moins que le prompt."""
    for reply_open in ("<r><m>", "<r> a", "<u>"):
        server.reply_open = reply_open
        service = SGLangService(server.url)
        assert service.chat_skeleton({}).user_to_assistant == "</u><r>"
        (check,) = [b for path, b in server.requests if path == "/generate"][-1:]
        assert check["input_ids"][-2:] == [VOCAB.index("<r>"), VOCAB.index("Bonjour")]
        tokens_server, tokens_pieces = service.check_skeleton({})
        assert tokens_server == tokens_pieces


def test_a_reply_suffix_the_template_does_not_write_is_rejected(server):
    """La suite déclarée doit être exactement ce que le gabarit écrit devant une
    réponse au-delà du prompt de génération : ni absente, ni incomplète."""
    for reply_open in ("<r>", "<r><m> a", "<u><m>"):
        server.reply_open = reply_open
        with pytest.raises(SGLangError, match="suite_ouverture"):
            SGLangService(server.url).chat_skeleton({}, reply_suffix="<m>")


def test_a_reply_suffix_needs_each_sentinel_once_in_the_written_reply(server):
    """Le gabarit répète le message de l'utilisateur après la réponse : la suite
    ne peut pas être vérifiée. Sans suite, ce gabarit reste accepté, comme
    avant."""
    server.reply_open = "<r><m>"
    server.end_text = "§UTILISATEUR§</r>"
    with pytest.raises(SGLangError, match="marqueur"):
        SGLangService(server.url).chat_skeleton({}, reply_suffix="<m>")
    server.end_text = "</r>§UTILISATEUR§</r>"  # fin de tour : un seul token spécial
    with pytest.raises(SGLangError, match="marqueur"):
        SGLangService(server.url).chat_skeleton({}, reply_suffix="<m>")


def test_without_a_reply_suffix_a_repeated_user_sentinel_is_accepted_as_before(server):
    server.end_text = "§UTILISATEUR§</r>"
    skeleton = SGLangService(server.url).chat_skeleton({})
    assert (skeleton.user_to_assistant, skeleton.end_of_turn) == ("</u><r>", "§UTILISATEUR§</r>")


def test_a_reply_suffix_needs_the_reply_after_the_user_message(server):
    """Une réponse écrite avant le message de l'utilisateur : marqueur mal
    placé, et non une suite que le gabarit n'écrirait pas."""
    original = server.render

    def reply_first(messages, add_generation_prompt):
        if add_generation_prompt:
            return original(messages, add_generation_prompt)
        return "<d><s>§SYSTEME§</s><r><m>§REPONSE§</r><u>§UTILISATEUR§</u>"

    server.render = reply_first
    with pytest.raises(SGLangError, match="marqueur §REPONSE§"):
        SGLangService(server.url).chat_skeleton({}, reply_suffix="<m>")


def test_a_reply_suffix_welded_to_the_generation_prompt_is_rejected(server):
    """Le gabarit écrit `<r> b` devant une réponse, et le tokeniseur en fait un
    seul token ; la suite ` b`, tokenisée à part, donnerait deux tokens : le
    participant n'enverrait pas ce que le gabarit écrit."""
    server.reply_open = "<r> b"
    with pytest.raises(SGLangError, match="soudure"):
        SGLangService(server.url).chat_skeleton({}, reply_suffix=" b")


def test_check_skeleton_keeps_its_positional_arguments(server):
    """`check_skeleton(options, end_token, system, user)` : la suite ne se
    passe que par son nom."""
    service = SGLangService(server.url)
    tokens_server, tokens_pieces = service.check_skeleton({}, None, "Consignes.", "Bonjour.")
    assert tokens_server == tokens_pieces


def test_a_misplaced_sentinel_fails(server):
    server.end_text = "§REPONSE§"  # le marqueur de la réponse apparaît deux fois
    with pytest.raises(SGLangError, match="marqueur"):
        SGLangService(server.url).chat_skeleton({})


def test_the_end_token_is_checked_under_a_constraint(server):
    service = SGLangService(server.url)
    service.chat_skeleton({"enable_thinking": False})
    (body,) = [b for path, b in server.requests if path == "/generate"]
    assert body["token_ids_logprob"] == [END]
    assert "regex" in body["sampling_params"]
    assert body["input_ids"][-1] == VOCAB.index("Bonjour")  # après une réponse complète


def test_the_end_token_is_the_special_token_of_the_end_of_turn(server):
    """Une fin de tour qui commence par un token ordinaire (une espace, par
    exemple) : seul le token spécial est la fin de tour."""
    server.end_text = " a</r>"
    service = ready(server)
    server.generate = lambda body: {"text": " b a", "output_ids": [11, 10],
                                    "meta_info": {"finish_reason": {"type": "length"}}}
    cut = service.generate(service.context([1]), [], 2, Sampling(), None, None, CancelToken())
    assert (cut.text, cut.tokens, cut.end_of_turn) == (" b a", (11, 10), False)


def test_an_end_of_turn_without_a_single_special_token_must_be_declared(server):
    for end_text in (" a", "</r></u>"):
        server.end_text = end_text
        with pytest.raises(SGLangError, match="fin_de_tour"):
            SGLangService(server.url).chat_skeleton({})
    service = SGLangService(server.url)
    service.chat_skeleton({}, end_token="</r>")
    server.generate = lambda body: {"text": " a", "output_ids": [10, END],
                                    "meta_info": {"finish_reason": {"type": "length"}}}
    out = service.generate(service.context([1]), [], 2, Sampling(), None, None, CancelToken())
    assert (out.tokens, out.end_of_turn) == ((10,), True)


def test_the_declared_end_token_replaces_the_template_one(server):
    """Le gabarit finit ses tours par `</r>`, mais le modèle émet `<|r|>`
    (comme gpt-oss) : la fiche le déclare."""
    server.ends = {VOCAB.index("<|r|>")}
    with pytest.raises(SGLangError):
        SGLangService(server.url).chat_skeleton({})
    SGLangService(server.url).chat_skeleton({}, end_token="<|r|>")


def test_a_declared_end_token_is_a_single_token(server):
    with pytest.raises(SGLangError, match="un token attendu"):
        SGLangService(server.url).chat_skeleton({}, end_token=" a b")


def test_an_end_token_the_server_does_not_stop_on_is_rejected(server):
    """Sous contrainte, SGLang interdit un token spécial qui n'est pas un token
    de fin du modèle : le modèle ne pourrait jamais finir son tour."""
    server.ends = set()
    with pytest.raises(SGLangError, match="generation_config"):
        SGLangService(server.url).chat_skeleton({})


def test_generate_needs_the_chat_skeleton_first(server):
    service = SGLangService(server.url)
    with pytest.raises(SGLangError, match="chat_skeleton"):
        service.generate(service.context([1]), [], 3, Sampling(), None, None, CancelToken())


def test_score_is_one_grouped_request_with_priority(server):
    service = SGLangService(server.url)
    context = service.context([1, 2])
    scores = service.score(context, [[10], [11]], [7, 8, 9], (3, 4), CancelToken())
    assert scores[0] == pytest.approx({7: 0.75, 8: 0.25, 9: 0.0})
    assert scores[1] == pytest.approx({7: 0.5, 8: 0.5, 9: 0.0})
    (body,) = generations(server)
    assert body["input_ids"] == [[1, 2, 10], [1, 2, 11]]
    assert body["token_ids_logprob"] == [7, 8, 9]
    assert len(set(body["rid"])) == 2
    assert body["priority"] < SGLangService(server.url)._priority_field((3, 5))["priority"]


def test_score_adds_the_most_probable_tokens_when_asked(server):
    service = SGLangService(server.url, top_logprobs=3)
    scores = service.score(service.context([1]), [[10]], [7, 8, 9], None, CancelToken())
    assert scores[0] == pytest.approx({7: 0.75, 8: 0.25, 9: 0.0, 12: 0.05})
    assert generations(server)[0]["top_logprobs_num"] == 3


def test_score_asks_no_extra_tokens_by_default(server):
    service = SGLangService(server.url)
    service.score(service.context([1]), [[10]], [7, 8, 9], None, CancelToken())
    assert "top_logprobs_num" not in generations(server)[0]


def test_a_negative_top_logprobs_is_refused():
    with pytest.raises(ValueError):
        SGLangService(top_logprobs=-1)


def test_score_fails_on_malformed_top_logprobs(server):
    service = SGLangService(server.url, top_logprobs=2)
    base = server.score
    def broken(ids, body):
        result = base(ids, body)
        result["meta_info"]["output_top_logprobs"] = [[[0.5, 12, None]]]  # log-probabilité > 0
        return result
    server.score = broken
    with pytest.raises(SGLangError):
        service.score(service.context([1]), [[10]], [7], None, CancelToken())


def test_without_priority_no_priority_is_sent(server):
    service = ready(server, priority=False)
    service.score(service.context([1]), [[10]], [7], (3, 4), CancelToken())
    service.generate(service.context([1]), [], 3, Sampling(top_p=0.9), None, (3, 4),
                     CancelToken())
    assert all("priority" not in body for body in generations(server))
    assert generations(server)[-1]["sampling_params"]["top_p"] == 0.9


def test_score_fails_on_an_item_aborted_by_the_server(server):
    service = SGLangService(server.url)
    server.score = lambda ids, body: Server.aborted_result()
    with pytest.raises(SGLangError):
        service.score(service.context([1]), [[10]], [7], None, CancelToken())


def test_score_fails_when_results_are_missing(server):
    """Un lot rendu incomplet ne passe pas : les frontières manquantes
    vaudraient « ne rien faire » sans trace."""
    service = SGLangService(server.url)
    handle = server.handle
    server.handle = lambda path, body: handle(path, body)[:1]
    with pytest.raises(SGLangError, match="1 résultats pour 2 fins"):
        service.score(service.context([1]), [[10], [11]], [7, 8], None, CancelToken())


def test_a_generation_aborted_by_the_server_fails(server):
    service = ready(server)
    server.generate = lambda body: Server.aborted_result()
    with pytest.raises(SGLangError, match="interrompue"):
        service.generate(service.context([1]), [], 3, Sampling(), None, None, CancelToken())


def test_end_of_turn_on_the_last_allowed_token_is_recognized(server):
    """Selon la version du serveur, une fin de tour sur le dernier token permis
    peut être rapportée en fin `length`."""
    service = ready(server)
    server.generate = lambda body: {"text": " a", "output_ids": [10, END],
                                    "meta_info": {"finish_reason": {"type": "length"}}}
    out = service.generate(service.context([1]), [], 2, Sampling(), None, None, CancelToken())
    assert (out.text, out.tokens, out.end_of_turn) == (" a", (10,), True)


def test_generate_reports_end_of_turn_without_its_token(server):
    service = ready(server)
    sampling = Sampling(temperature=0.7, top_k=64)
    out = service.generate(service.context([1]), [2], 3, sampling, "[a-z ]*", None,
                           CancelToken())
    assert (out.text, out.tokens, out.end_of_turn) == (" a b", (10, 11), True)
    body = generations(server)[-1]
    assert body["input_ids"] == [1, 2]
    assert body["sampling_params"] == {"max_new_tokens": 3, "temperature": 0.7, "top_k": 64,
                                       "regex": "[a-z ]*"}
    cut = service.generate(service.context([1]), [], 1, sampling, None, None, CancelToken())
    assert (cut.text, cut.tokens, cut.end_of_turn) == (" a", (10,), False)


def cancel_while_blocked(server, call):
    """Lance `call(token)` contre un serveur qui bloque, l'annule une fois la
    requête arrivée ; l'issue de l'appel."""
    server.block.set()
    token = CancelToken()
    outcome = []

    def run():
        try:
            call(token)
            outcome.append("fini")
        except Cancelled:
            outcome.append("annulé")

    thread = threading.Thread(target=run)
    thread.start()
    while not generations(server):
        threading.Event().wait(0.01)
    token.cancel()
    thread.join(1)
    return outcome


def wait_for(condition):
    for _ in range(200):  # l'annulation part en arrière-plan
        if condition():
            return True
        threading.Event().wait(0.01)
    return False


def test_cancel_aborts_the_request_by_its_exact_id(server):
    service = ready(server)
    outcome = cancel_while_blocked(server, lambda token: service.generate(
        service.context([1]), [], 5, Sampling(), None, None, token))
    assert outcome == ["annulé"]  # la connexion coupée : l'appel revient aussitôt
    rid = generations(server)[0]["rid"]
    assert wait_for(lambda: rid in server.aborted)


def test_cancel_during_a_grouped_score_aborts_every_request(server):
    service = SGLangService(server.url)
    outcome = cancel_while_blocked(server, lambda token: service.score(
        service.context([1]), [[10], [11], [12]], [7], None, token))
    assert outcome == ["annulé"]
    rids = set(generations(server)[0]["rid"])
    assert len(rids) == 3
    assert wait_for(lambda: rids <= server.aborted)


def test_a_failed_abort_is_sent_again(server):
    """Le premier envoi de l'annulation échoue : l'appel revient quand même
    annulé (la connexion coupée), et un renvoi passe."""
    service = ready(server)
    server.failing_aborts = 1
    outcome = cancel_while_blocked(server, lambda token: service.generate(
        service.context([1]), [], 5, Sampling(), None, None, token))
    assert outcome == ["annulé"]
    rid = generations(server)[0]["rid"]
    assert wait_for(lambda: rid in server.aborted)
    sent = [b["rid"] for path, b in server.requests if path == "/abort_request"]
    assert sent[:2] == [rid, rid]  # le premier a échoué, le renvoi a passé
    assert server.failing_aborts == 0


def test_an_http_error_is_an_sglang_error(server):
    server.override["/tokenize"] = (500, b"erreur interne")
    with pytest.raises(SGLangError, match="HTTP 500"):
        SGLangService(server.url).tokenize(" a")


def test_an_answer_that_is_not_json_is_an_sglang_error(server):
    """Un mandataire qui répond une page d'erreur, avec un statut 200."""
    service = ready(server)
    server.override["/generate"] = (200, b"Bad Gateway")
    with pytest.raises(SGLangError, match="JSON"):
        service.generate(service.context([1]), [], 3, Sampling(), None, None, CancelToken())


def test_a_missing_field_is_an_sglang_error(server):
    server.override["/tokenize"] = (200, b'{"ids": [1]}')
    with pytest.raises(SGLangError, match="réponse inattendue"):
        SGLangService(server.url).tokenize(" a")
    server.override["/generate"] = (200, b'{"text": "1"}')
    service = SGLangService(server.url)
    with pytest.raises(SGLangError, match="réponse inattendue"):
        service.score(service.context([1]), [[10]], [7], None, CancelToken())


def test_a_server_that_hangs_up_is_unreachable(server):
    """Un serveur qui raccroche est injoignable : une sous-classe dédiée,
    pour que la boucle d'optimisation sache s'arrêter."""
    server.override["/tokenize"] = None
    with pytest.raises(ServerUnreachable, match="injoignable"):
        SGLangService(server.url).tokenize(" a")


def test_an_unexpected_answer_stays_a_plain_sglang_error(server):
    server.override["/generate"] = (200, b'{"text": "1"}')
    service = SGLangService(server.url)
    with pytest.raises(SGLangError) as excinfo:
        service.score(service.context([1]), [[10]], [7], None, CancelToken())
    assert not isinstance(excinfo.value, ServerUnreachable)


def test_the_url_is_plain_http_without_a_path(server):
    for url in ("https://127.0.0.1:30000", "http://127.0.0.1:30000/v1", "127.0.0.1:30000",
                "http://:30000", "http://127.0.0.1:30000?x=1"):
        with pytest.raises(ValueError):
            SGLangService(url)
    assert SGLangService(server.url + "/").tokenize(" a") == [10]


def test_a_stop_on_another_end_token_of_the_model_drops_it(server):
    """Le serveur s'arrête sur un autre token de fin du modèle que la fin de
    tour (`<eos>` chez Gemma, par exemple) : c'est une fin de tour, et le
    token est retiré."""
    service = ready(server)
    other = VOCAB.index("<|r|>")
    server.generate = lambda body: {"text": " a", "output_ids": [10, other],
                                    "meta_info": {"finish_reason": {"type": "stop",
                                                                    "matched": other}}}
    out = service.generate(service.context([1]), [], 5, Sampling(), None, None, CancelToken())
    assert (out.tokens, out.end_of_turn) == ((10,), True)


def test_a_stop_whose_token_is_not_in_the_output_drops_nothing(server):
    service = ready(server)
    server.generate = lambda body: {"text": " a b", "output_ids": [10, 11],
                                    "meta_info": {"finish_reason": {"type": "stop",
                                                                    "matched": 99}}}
    out = service.generate(service.context([1]), [], 5, Sampling(), None, None, CancelToken())
    assert (out.tokens, out.end_of_turn) == ((10, 11), True)


@pytest.mark.parametrize("answer", [
    {"meta_info": {"finish_reason": {"type": "stop"}}},  # ni texte ni tokens
    {"text": " a", "meta_info": {"finish_reason": {"type": "stop"}}},
    {"output_ids": [10], "meta_info": {"finish_reason": {"type": "stop"}}},
    {"text": " a", "output_ids": [10], "meta_info": {}},  # sans fin rapportée
    {"text": " a", "output_ids": ["10"], "meta_info": {"finish_reason": {"type": "stop"}}},
    {"text": None, "output_ids": [10], "meta_info": {"finish_reason": {"type": "stop"}}},
    {"text": " a", "output_ids": [10], "meta_info": {"finish_reason": 3}},
    # plus de tokens que demandé (3)
    {"text": " a b c d", "output_ids": [10, 11, 12, 10],
     "meta_info": {"finish_reason": {"type": "length"}}},
])
def test_an_incomplete_generation_is_an_sglang_error(server, answer):
    service = ready(server)
    server.generate = lambda body: answer
    with pytest.raises(SGLangError, match="réponse inattendue"):
        service.generate(service.context([1]), [], 3, Sampling(), None, None, CancelToken())


@pytest.mark.parametrize("logprobs", [
    [None], [[[None, 7, None], "x"]], [[["0.5", 7, None]]], [[[0.5, "7", None]]],
    [[[True, 7, None]]], [[[-0.1, True, None]]],
    [[[0.7, 7, None]]],  # une probabilité au-delà de 1
    [[[float("inf"), 7, None]]], [[[float("nan"), 7, None]]],
])
def test_malformed_logprobs_are_an_sglang_error(server, logprobs):
    service = SGLangService(server.url)
    server.score = lambda ids, body: {"meta_info": {"output_token_ids_logprobs": logprobs}}
    with pytest.raises(SGLangError, match="réponse inattendue"):
        service.score(service.context([1]), [[10]], [7], None, CancelToken())


def test_the_url_port_is_written_in_full(server):
    for url in ("http://127.0.0.1:", "http://127.0.0.1:0", "http://127.0.0.1:70000",
                "http://user:pw@127.0.0.1:30000", "http://:pw@127.0.0.1:30000",
                "http://127.0.0.1?", "http://127.0.0.1#", "http://127.0.0.1/;",
                "http://ho st:30000"):
        with pytest.raises(ValueError):
            SGLangService(url)
    SGLangService("http://[::1]")  # IPv6 sans port : le port 80
    SGLangService("http://[::1]:30000")


def test_a_candidate_missing_from_the_scores_is_an_sglang_error(server):
    service = SGLangService(server.url)
    server.score = lambda ids, body: {
        "meta_info": {"output_token_ids_logprobs": [[[-0.1, 7, None]]]}}
    with pytest.raises(SGLangError, match="candidat absent"):
        service.score(service.context([1]), [[10]], [7, 8], None, CancelToken())


@pytest.fixture
def kept_server():
    s = Server(keep_alive=True)
    yield s
    s.close()


def test_simple_requests_share_one_kept_connection_per_thread(kept_server):
    """Tokeniser et détokeniser passent par une connexion gardée, une par
    fil : pas une connexion par requête (30 novembre 2026, conception 7.2)."""
    service = SGLangService(kept_server.url)
    for _ in range(20):
        service.detokenize([10, 11])
    assert len(kept_server.connections) == 1
    other = threading.Thread(target=lambda: service.detokenize([10]))
    other.start()
    other.join()
    assert len(kept_server.connections) == 2


def test_a_kept_connection_the_server_closed_is_replaced_and_the_request_sent_again(
        kept_server):
    service = SGLangService(kept_server.url)
    assert service.detokenize([10, 11]) == " a b"
    kept_server.drop_next = 1  # la connexion gardée sera fermée après cette réponse
    assert service.detokenize([10]) == " a"
    assert service.detokenize([11]) == " b"  # sur une connexion neuve, renvoyée
    assert len(kept_server.connections) == 2


def test_an_idle_kept_connection_is_not_reused(kept_server, monkeypatch):
    service = SGLangService(kept_server.url)
    service.detokenize([10])
    clock = time.monotonic() + 10
    monkeypatch.setattr(sglang.time, "monotonic", lambda: clock)
    service.detokenize([10])
    assert len(kept_server.connections) == 2


def test_generations_keep_their_own_connection(kept_server):
    """Une génération s'annule en coupant sa connexion : elle n'emprunte pas
    la connexion gardée."""
    service = ready(kept_server)
    before = set(kept_server.connections)
    service.generate(service.context([1]), [], 3, Sampling(), None, None, CancelToken())
    assert len(kept_server.connections - before) == 1


def test_connections_send_without_waiting_for_acknowledgements(kept_server):
    """Sans TCP_NODELAY, une connexion gardée attend 40 ms par requête
    (Nagle et accusés de réception retardés, 30 novembre 2026)."""
    service = SGLangService(kept_server.url)
    service.detokenize([10])
    conn, _ = service._kept.conn
    assert conn.sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)
