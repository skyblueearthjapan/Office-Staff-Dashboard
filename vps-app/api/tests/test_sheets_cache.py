"""シートのキャッシュ（API を呼ぶ間はロックを持たない・裏の読み直しは 1 本だけ・待たせるのは最初の 1 回だけ）。"""
import copy
import threading

import pytest

from app import sheets
from conftest import SAMPLE_RAW, Clock


class SlowFetcher:
    """2 回目からは release されるまで返さない偽物（裏の読み直しが走っている間を作る）。"""

    def __init__(self):
        self.calls = 0
        self.started = threading.Event()
        self.release = threading.Event()
        self.fail_next = False

    def __call__(self, settings):
        self.calls += 1
        raw = copy.deepcopy(SAMPLE_RAW)
        if self.calls > 1:
            self.started.set()
            assert self.release.wait(5)
            if self.fail_next:
                raise RuntimeError("Sheets API: HTTP 503")
            raw["APP_MASTER"][1][4] = f"読み直し{self.calls}"
        return raw


def threaded_cache(fetcher, clock):
    threads = []

    def spawn(fn):
        t = threading.Thread(target=fn, daemon=True)
        threads.append(t)
        t.start()

    return sheets.PortalCache(fetcher=fetcher, clock=clock, spawn=spawn), threads


def first_label(snap):
    return snap.data.apps[0].label


def test_stale_content_is_returned_immediately_and_only_one_refresh_runs(settings):
    slow, clock = SlowFetcher(), Clock()
    cache, threads = threaded_cache(slow, clock)
    assert first_label(cache.get(settings)) == "作業日報管理"  # 最初の 1 回だけは待って読む
    clock.now += 61
    snap = cache.get(settings)  # 裏の読み直しを始めて、前の内容をすぐ返す
    assert first_label(snap) == "作業日報管理" and not snap.stale
    assert slow.started.wait(5)
    # 読み直しの最中: ロックを持っていないので、ほかの人の表示も待たない。2 本目は始めない
    for _ in range(5):
        assert first_label(cache.get(settings)) == "作業日報管理"
    clock.now += 61
    cache.get(settings)
    assert len(threads) == 1 and slow.calls == 2
    slow.release.set()
    threads[0].join(5)
    assert first_label(cache.get(settings)) == "読み直し2"


def test_background_failure_keeps_last_good_and_marks_stale(settings):
    slow, clock = SlowFetcher(), Clock()
    cache, threads = threaded_cache(slow, clock)
    good = cache.get(settings)
    clock.now += 61
    slow.fail_next = True
    slow.release.set()
    cache.get(settings)
    threads[0].join(5)
    snap = cache.get(settings)
    assert first_label(snap) == "作業日報管理" and snap.stale
    assert snap.fetched_at == good.fetched_at
    # 失敗の後も 60 秒は読みに行かない
    clock.now += 30
    cache.get(settings)
    assert len(threads) == 1


def test_lock_is_not_held_while_calling_the_api(settings):
    seen = []
    cache = sheets.PortalCache(clock=Clock(), spawn=lambda fn: fn())

    def fetcher(s):
        seen.append(cache._lock.locked())
        return copy.deepcopy(SAMPLE_RAW)

    cache.fetcher = fetcher
    cache.get(settings)  # 最初の読み込み
    cache.clock.now += 61
    cache.get(settings)  # 裏の読み直し（ここではその場で走る）
    assert seen == [False, False]


def test_first_load_failure_raises_and_retries_each_time(settings):
    calls = []

    def failing(s):
        calls.append(1)
        raise RuntimeError("down")

    cache = sheets.PortalCache(fetcher=failing, clock=Clock(), spawn=lambda fn: fn())
    for _ in range(2):
        with pytest.raises(sheets.SheetUnavailable):
            cache.get(settings)
    assert len(calls) == 2


def test_spawn_failure_does_not_block_future_refreshes(settings):
    clock = Clock()
    attempts = []

    def spawn(fn):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("can't start new thread")
        fn()

    cache = sheets.PortalCache(fetcher=lambda s: copy.deepcopy(SAMPLE_RAW), clock=clock, spawn=spawn)
    cache.get(settings)
    clock.now += 61
    cache.get(settings)  # スレッドを作れなかった
    clock.now += 61
    cache.get(settings)  # 次の期限で、もう一度始められる
    assert len(attempts) == 2


def test_api_timeout_is_short():
    assert sheets.TIMEOUT_SECONDS <= 5
