import multiprocessing
import os
import threading

import pytest

from agent_harness.review import ReviewQueue


def _add(path, count):
    q = ReviewQueue(path)
    for n in range(count):
        q.add({"phone": "A56"}, {"price": n}, "deviation")


def test_eight_processes_adding_200_items_keep_200(tmp_path):
    path = tmp_path / "q.jsonl"
    ctx = multiprocessing.get_context("spawn")
    workers = [ctx.Process(target=_add, args=(path, 25)) for _ in range(8)]
    [w.start() for w in workers]
    [w.join() for w in workers]
    assert [w.exitcode for w in workers] == [0] * 8
    items = ReviewQueue(path).list()
    assert len(items) == 200 and len({i["id"] for i in items}) == 200


def test_deciding_while_others_add_loses_nothing(tmp_path):
    q = ReviewQueue(tmp_path / "q.jsonl")
    ids = [q.add({}, {}, "deviation") for _ in range(20)]
    adders = [threading.Thread(target=_add, args=(q.path, 20)) for _ in range(4)]
    deciders = [threading.Thread(target=lambda part: [q.decide(i, approve=True) for i in part], args=(ids[n::2],)) for n in range(2)]
    [t.start() for t in adders + deciders]
    [t.join() for t in adders + deciders]
    assert len(q.list("approved")) == 20 and len(q.list("open")) == 80


def test_one_item_is_decided_once(tmp_path):
    q = ReviewQueue(tmp_path / "q.jsonl")
    item, done = q.add({}, {}, "deviation"), []

    def decide(approve):
        try:
            done.append(q.decide(item, approve=approve)["status"])
        except ValueError:
            pass

    threads = [threading.Thread(target=decide, args=(n % 2 == 0,)) for n in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(done) == 1 and q.list(None)[0]["status"] == done[0]


def test_a_crash_while_saving_keeps_the_old_queue(tmp_path, monkeypatch):
    q = ReviewQueue(tmp_path / "q.jsonl")
    item = q.add({}, {}, "deviation")
    with monkeypatch.context() as m:
        m.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError):
            q.add({}, {}, "deviation")
    assert [i["id"] for i in q.list()] == [item]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["q.jsonl", "q.jsonl.lock"]
    assert q.add({}, {}, "deviation") and len(q.list()) == 2      # and the lock is free again
