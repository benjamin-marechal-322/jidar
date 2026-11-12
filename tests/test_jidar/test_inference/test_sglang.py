"""L'adaptateur SGLang contre un faux serveur HTTP local, qui imite les points
d'entrée utilisés (`/tokenize`, `/detokenize`, `/generate`,
`/abort_request`)."""

import json
import math
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from jidar.inference import Cancelled, CancelToken, Sampling, SGLangError, SGLangService

VOCAB = ["<d>", "<s>", "</s>", "<u>", "</u>", "<r>", "</r>", "1", "2", "3", " a", " b", " c",
         "§SYSTEME§", "§UTILISATEUR§", "§REPONSE§", "Consignes.", "Bonjour."]
EOS = 99


def tokenize(text):
    ids = []
    while text:
        piece = max((v for v in VOCAB if text.startswith(v)), key=len)
        ids.append(VOCAB.index(piece))
        text = text[len(piece):]
    return ids


def render(messages, add_generation_prompt):
    text = "<d>"
    for message in messages:
        tag = {"system": "s", "user": "u", "assistant": "r"}[message["role"]]
        text += f"<{tag}>{message['content']}</{tag}>"
    return text + ("<r>" if add_generation_prompt else "")


class Server:
    def __init__(self):
        self.requests = []
        self.aborted = set()
        self.block = threading.Event()  # ouverte : les générations bloquent jusqu'à leur annulation
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                server.requests.append((self.path, body))
                out = server.handle(self.path, body)
                data = json.dumps(out).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:  # le client a coupé la connexion (annulation)
                    pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def handle(self, path, body):
        if path == "/tokenize":
            if "messages" in body:
                return {"tokens": tokenize(render(body["messages"],
                                                  body.get("add_generation_prompt", False)))}
            return {"tokens": tokenize(body["prompt"])}
        if path == "/detokenize":
            return {"text": "".join(VOCAB[t] for t in body["tokens"])}
        if path == "/abort_request":
            self.aborted.add(body["rid"])
            return None
        if path == "/generate":
            if isinstance(body["input_ids"][0], list):  # requête groupée : des scores
                return [self.score(ids, body) for ids in body["input_ids"]]
            return self.generate(body)
        raise AssertionError(path)

    def score(self, ids, body):
        # la probabilité de « 1 » dépend du dernier token d'entrée
        p = {10: 0.75, 11: 0.5}.get(ids[-1], 0.1)
        items = [[math.log(p), 7, None], [math.log(1 - p), 8, None], [None, 9, None]]
        return {"text": "1", "meta_info": {"output_token_ids_logprobs": [items]}}

    def generate(self, body):
        if self.block.is_set():
            while body["rid"] not in self.aborted:
                threading.Event().wait(0.01)
            return {"text": "", "output_ids": [], "meta_info": {"finish_reason": {"type": "abort"}}}
        n = body["sampling_params"]["max_new_tokens"]
        if n >= 3:
            return {"text": " a b", "output_ids": [10, 11, EOS],
                    "meta_info": {"finish_reason": {"type": "stop", "matched": EOS}}}
        return {"text": " a b"[: 2 * n], "output_ids": [10, 11][:n],
                "meta_info": {"finish_reason": {"type": "length"}}}

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def server():
    s = Server()
    yield s
    s.close()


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


def test_score_is_one_grouped_request_with_priority(server):
    service = SGLangService(server.url)
    context = service.context([1, 2])
    scores = service.score(context, [[10], [11]], [7, 8, 9], (3, 4), CancelToken())
    assert scores[0] == pytest.approx({7: 0.75, 8: 0.25, 9: 0.0})
    assert scores[1] == pytest.approx({7: 0.5, 8: 0.5, 9: 0.0})
    (body,) = [b for path, b in server.requests if path == "/generate"]
    assert body["input_ids"] == [[1, 2, 10], [1, 2, 11]]
    assert body["token_ids_logprob"] == [7, 8, 9]
    assert len(set(body["rid"])) == 2
    assert body["priority"] < SGLangService(server.url)._priority_field((3, 5))["priority"]


def test_score_fails_on_an_item_aborted_by_the_server(server):
    service = SGLangService(server.url)
    server.score = lambda ids, body: {"meta_info": {"finish_reason": {"type": "abort"}}}
    with pytest.raises(SGLangError):
        service.score(service.context([1]), [[10]], [7], None, CancelToken())


def test_end_of_turn_on_the_last_allowed_token_is_recognized(server):
    """Selon la version du serveur, une fin de tour sur le dernier token permis
    peut être rapportée en fin `length`."""
    service = SGLangService(server.url)
    service.generate(service.context([1]), [], 3, Sampling(), None, None, CancelToken())
    server.generate = lambda body: {"text": " a", "output_ids": [10, EOS],
                                    "meta_info": {"finish_reason": {"type": "length"}}}
    out = service.generate(service.context([1]), [], 2, Sampling(), None, None, CancelToken())
    assert (out.text, out.tokens, out.end_of_turn) == (" a", (10,), True)


def test_generate_reports_end_of_turn_without_its_token(server):
    service = SGLangService(server.url)
    sampling = Sampling(temperature=0.7, top_k=64)
    out = service.generate(service.context([1]), [2], 3, sampling, "[a-z ]*", None,
                           CancelToken())
    assert (out.text, out.tokens, out.end_of_turn) == (" a b", (10, 11), True)
    body = server.requests[-1][1]
    assert body["input_ids"] == [1, 2]
    assert body["sampling_params"] == {"max_new_tokens": 3, "temperature": 0.7, "top_k": 64,
                                       "regex": "[a-z ]*"}
    cut = service.generate(service.context([1]), [], 1, sampling, None, None, CancelToken())
    assert (cut.text, cut.tokens, cut.end_of_turn) == (" a", (10,), False)


def test_cancel_aborts_the_request_by_its_exact_id(server):
    service = SGLangService(server.url)
    server.block.set()
    token = CancelToken()
    outcome = []

    def call():
        try:
            service.generate(service.context([1]), [], 5, Sampling(), None, None, token)
            outcome.append("fini")
        except Cancelled:
            outcome.append("annulé")

    thread = threading.Thread(target=call)
    thread.start()
    while not any(path == "/generate" for path, _ in server.requests):
        threading.Event().wait(0.01)
    token.cancel()
    thread.join(1)
    assert outcome == ["annulé"]  # la connexion coupée : l'appel revient aussitôt
    rid = next(b["rid"] for path, b in server.requests if path == "/generate")
    for _ in range(200):  # l'annulation part en arrière-plan
        if rid in server.aborted:
            break
        threading.Event().wait(0.01)
    assert rid in server.aborted
