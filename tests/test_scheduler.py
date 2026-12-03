"""scheduler：cron/间隔解析、注册冻结、任务隔离与优雅停止。"""

from __future__ import annotations

import threading
import time

import pytest

from python_infra import logger, scheduler


@pytest.fixture(autouse=True)
def clean():
    logger.init("error")
    scheduler._jobs.clear()
    scheduler._frozen = False
    yield
    scheduler._jobs.clear()
    scheduler._frozen = False


def test_rejects_bad_spec_and_duplicate():
    with pytest.raises(ValueError):
        scheduler.mount("bad", "not a cron", lambda: None)
    scheduler.mount("ok", "@every 1s", lambda: None)
    with pytest.raises(ValueError, match="already mounted"):
        scheduler.mount("ok", "0 * * * *", lambda: None)


def test_accepts_go_style_every_and_standard_cron():
    scheduler.mount("every", "@every 30s", lambda: None)
    scheduler.mount("five", "*/5 * * * *", lambda: None)
    scheduler.mount("six", "0 */5 * * * *", lambda: None)
    scheduler.mount("daily", "@daily", lambda: None)


def test_runs_jobs_and_isolates_failures():
    calls = []

    def boom():
        raise RuntimeError("kaboom")

    scheduler.mount("tick", "@every 50ms", lambda: calls.append(1))
    scheduler.mount("boom", "@every 50ms", boom)
    stop = threading.Event()
    thread = threading.Thread(target=scheduler.run, args=(stop,))
    thread.start()
    time.sleep(0.3)
    stop.set()
    thread.join(timeout=3)
    assert not thread.is_alive()
    assert calls  # panic 任务没有拖垮调度器


def test_run_freezes_registration():
    stop = threading.Event()
    thread = threading.Thread(target=scheduler.run, args=(stop,))
    thread.start()
    time.sleep(0.1)
    try:
        with pytest.raises(RuntimeError, match="frozen"):
            scheduler.mount("late", "@every 1s", lambda: None)
    finally:
        stop.set()
        thread.join(timeout=3)
    with pytest.raises(RuntimeError, match="already started"):
        scheduler.run(threading.Event())
