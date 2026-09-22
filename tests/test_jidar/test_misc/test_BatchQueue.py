# généré par ClaudeAI
import threading
import time

import pytest

from jidar.misc.BatchQueue import BatchQueue


def test_put_and_get_all():
    batch_queue = BatchQueue()
    batch_queue.put("a")
    batch_queue.put("b")
    assert batch_queue.get_all() == ["a", "b"]


def test_get_all_empty():
    batch_queue = BatchQueue()
    assert batch_queue.get_all() == []


def test_get_all_clears_batch_queue():
    batch_queue = BatchQueue()
    batch_queue.put("a")
    batch_queue.get_all()
    assert batch_queue.get_all() == []


def test_wait_not_empty_returns_true_when_item_present():
    batch_queue = BatchQueue()
    batch_queue.put("a")
    assert batch_queue.wait_not_empty(timeout=1) is True


def test_wait_not_empty_does_not_consume():
    batch_queue = BatchQueue()
    batch_queue.put("a")
    batch_queue.wait_not_empty(timeout=1)
    assert batch_queue.get_all() == ["a"]  # l'élément est toujours là


def test_wait_not_empty_timeout_on_empty_batch_queue():
    batch_queue = BatchQueue()
    start = time.monotonic()
    result = batch_queue.wait_not_empty(timeout=0.2)
    elapsed = time.monotonic() - start
    assert result is False
    assert elapsed >= 0.2


def test_wait_not_empty_woken_up_by_put():
    batch_queue = BatchQueue()
    result = {}

    def waiter():
        result["value"] = batch_queue.wait_not_empty(timeout=5)

    t = threading.Thread(target=waiter)
    t.start()
    time.sleep(0.1)  # laisse le thread entrer dans wait_for
    batch_queue.put("a")
    t.join()

    assert result["value"] is True


def test_get_all_wait_blocks_until_item_available():
    batch_queue = BatchQueue()
    result = {}

    def receiver():
        result["items"] = batch_queue.get_all_wait(timeout=5)

    t = threading.Thread(target=receiver)
    t.start()
    time.sleep(0.1)
    batch_queue.put("a")
    t.join()

    assert result["items"] == ["a"]


def test_get_all_wait_timeout_returns_empty_list():
    batch_queue = BatchQueue()
    items = batch_queue.get_all_wait(timeout=0.2)
    assert items == []


def test_multiple_producers_no_lost_messages():
    batch_queue = BatchQueue()

    def producer(n):
        for i in range(n):
            batch_queue.put(i)

    threads = [threading.Thread(target=producer, args=(50,)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(batch_queue.get_all()) == 200
