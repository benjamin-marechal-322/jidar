import threading

import pytest

from jidar.inference import (
    BACKGROUND_PRIORITY,
    Cancelled,
    CancelToken,
    Context,
    FakeInferenceService,
    Sampling,
    TokenCache,
    deadline_priority,
)


def test_deadline_priority_preserves_order():
    deadlines = [(0, 0), (0, 5), (1, 0), (1, 3), (40, 2000)]
    priorities = [deadline_priority(d) for d in deadlines]
    assert priorities == sorted(priorities)
    assert len(set(priorities)) == len(priorities)
    assert all(p < BACKGROUND_PRIORITY for p in priorities)
    assert deadline_priority(None) == BACKGROUND_PRIORITY


def test_deadline_priority_rejects_out_of_range():
    with pytest.raises(ValueError):
        deadline_priority((0, -1))


def test_context_extends_without_changing_the_original():
    base = Context((1, 2))
    longer = base.extend([3])
    assert base.tokens == (1, 2)
    assert longer.tokens == (1, 2, 3)
    assert len(longer) == 3


def test_cancel_token_calls_watchers_once_and_fails_later_calls():
    token = CancelToken()
    seen = []
    with pytest.raises(Cancelled):
        with token.watch(lambda: seen.append("abort")):
            token.cancel()
            token.cancel()
    assert seen == ["abort"]
    assert token.cancelled
    with pytest.raises(Cancelled):
        token.check()
    with pytest.raises(Cancelled):
        with token.watch(lambda: None):
            pass


def test_watch_unregisters_after_the_block():
    token = CancelToken()
    seen = []
    with token.watch(lambda: seen.append("abort")):
        pass
    token.cancel()
    assert seen == []


def test_token_cache_tokenizes_each_text_once():
    calls = []

    def tokenize(text):
        calls.append(text)
        return [len(text)]

    cache = TokenCache(tokenize)
    assert cache("abc") == [3]
    assert cache("abc") == [3]
    assert calls == ["abc"]
    assert len(cache) == 1


def test_fake_tokenizes_by_word_and_round_trips():
    service = FakeInferenceService()
    tokens = service.tokenize("Bonjour à tous\n")
    assert [service.token_text(t) for t in tokens] == ["Bonjour", " à", " tous", "\n"]
    assert service.detokenize(tokens) == "Bonjour à tous\n"
    assert service.tokenize("à") != service.tokenize(" à")


def test_fake_score_gives_candidate_probabilities_per_branch():
    def scorer(text, candidates):
        return {"1": 0.75, "2": 0.25} if text.endswith("A") else {"2": 1.0}

    service = FakeInferenceService(scorer=scorer)
    context = service.context(service.tokenize("tronc"))
    candidates = service.tokenize("1") + service.tokenize("2") + service.tokenize("3")
    branches = [service.tokenize(" A"), service.tokenize(" B")]
    result = service.score(context, branches, candidates, (3, 4), CancelToken())
    one, two, three = candidates
    assert result == [{one: 0.75, two: 0.25, three: 0.0}, {one: 0.0, two: 1.0, three: 0.0}]
    assert service.calls[0].kind == "score"
    assert service.calls[0].deadline == (3, 4)
    assert service.calls[0].texts == ("tronc A", "tronc B")


def test_fake_score_adds_the_other_tokens_given_by_the_scorer():
    service = FakeInferenceService(scorer=lambda text, candidates: {"1": 0.5, " oui": 0.25})
    (one,) = service.tokenize("1")
    (result,) = service.score(service.context([]), [[]], [one], None, CancelToken())
    assert result == {one: 0.5, service.tokenize(" oui")[0]: 0.25}


def test_fake_generate_truncates_to_max_tokens():
    service = FakeInferenceService(generator=lambda text: (" un deux trois", True))
    context = service.context(service.tokenize("début"))
    whole = service.generate(context, [], 5, Sampling(), None, None, CancelToken())
    assert (whole.text, whole.end_of_turn) == (" un deux trois", True)
    cut = service.generate(context, [], 2, Sampling(), None, None, CancelToken())
    assert (cut.text, cut.end_of_turn) == (" un deux", False)
    assert len(cut.tokens) == 2


def test_fake_generate_checks_the_constraint():
    service = FakeInferenceService(generator=lambda text: (" [crochet]", True))
    context = service.context([])
    with pytest.raises(ValueError):
        service.generate(context, [], 5, Sampling(), r"[a-z ]*", None, CancelToken())


def test_fake_call_blocked_at_the_gate_returns_cancelled():
    service = FakeInferenceService()
    service.gate.clear()
    token = CancelToken()
    outcome = []

    def call():
        try:
            service.score(service.context([]), [[]], service.tokenize("1"), None, token)
            outcome.append("fini")
        except Cancelled:
            outcome.append("annulé")

    thread = threading.Thread(target=call)
    thread.start()
    assert service.waiting.wait(2)
    token.cancel()
    thread.join(2)
    assert outcome == ["annulé"]
    assert not service.waiting.is_set()  # l'appel annulé n'attend plus


def test_fake_call_with_cancelled_token_fails_at_once():
    service = FakeInferenceService()
    token = CancelToken()
    token.cancel()
    with pytest.raises(Cancelled):
        service.generate(service.context([]), [], 3, Sampling(), None, None, token)
