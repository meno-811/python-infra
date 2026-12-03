"""定时任务：APScheduler 包装，带 panic 隔离与优雅停止（对齐 Go 版 scheduler）。"""

from __future__ import annotations

import logging
import threading
import traceback
from typing import Any, Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from .. import logger

JobFn = Callable[[], Any]

_jobs: dict[str, tuple[str, JobFn]] = {}
_frozen = False
_lock = threading.RLock()


def _parse_trigger(spec: str) -> Any:
    """支持 5/6 段 cron、宏（@daily 等）和 Go 风格的 @every 30s。"""
    text = spec.strip()
    if text.lower().startswith("@every "):
        from ..conf.duration import parse_duration

        seconds = parse_duration(text[len("@every ") :]).total_seconds()
        if seconds <= 0:
            raise ValueError(f"invalid @every duration {spec!r}")
        # apscheduler 无类型标注，pyright 从默认值 0 推断 seconds: int；运行期 timedelta 接受 float
        return IntervalTrigger(seconds=seconds)  # pyright: ignore[reportArgumentType]
    if text.startswith("@"):
        return CronTrigger.from_crontab(" ".join(_MACROS[text.lower()]))
    fields = text.split()
    if len(fields) == 5:
        return CronTrigger.from_crontab(text)
    if len(fields) == 6:
        # 6 段：秒 分 时 日 月 周
        second, minute, hour, day, month, weekday = fields
        return CronTrigger(
            second=second, minute=minute, hour=hour, day=day, month=month, day_of_week=weekday
        )
    raise ValueError(f"invalid cron spec {spec!r}")


_MACROS = {
    "@yearly": ("0", "0", "1", "1", "*"),
    "@annually": ("0", "0", "1", "1", "*"),
    "@monthly": ("0", "0", "1", "*", "*"),
    "@weekly": ("0", "0", "*", "*", "0"),
    "@daily": ("0", "0", "*", "*", "*"),
    "@midnight": ("0", "0", "*", "*", "*"),
    "@hourly": ("0", "*", "*", "*", "*"),
}


def mount(name: str, spec: str, fn: JobFn) -> None:
    """注册任务；spec 非法立即报错，任务名不可重复，必须在 run 前完成。"""
    with _lock:
        if _frozen:
            raise RuntimeError("scheduler.mount: job registration is frozen")
        if not name.strip():
            raise ValueError("scheduler.mount: empty job name")
        if fn is None:
            raise ValueError(f"scheduler.mount: nil function for {name!r}")
        if name in _jobs:
            raise ValueError(f"scheduler.mount: job {name!r} is already mounted")
        _parse_trigger(spec)  # 校验
        _jobs[name] = (spec, fn)


def _run_job(name: str, fn: JobFn) -> None:
    log = logger.L("module", "scheduler")
    try:
        result = fn()
        log.info("job done", job=name)
        if result is not None:
            log.debug("job result", job=name, result=result)
    except Exception as exc:  # noqa: BLE001 - 与 Go 版一致：任务失败只记日志
        log.error("job failed", job=name, error=str(exc))
        log.debug("job traceback", job=name, traceback=traceback.format_exc())


def run(stop_event: threading.Event) -> None:
    """启动全部任务并阻塞到 stop_event；停止时等待正在执行的任务结束。"""
    global _frozen
    log = logger.L("module", "scheduler")
    # APScheduler 自己的 INFO 日志（"Scheduler started" 等）会绕过统一格式，压到 WARNING。
    logging.getLogger("apscheduler").setLevel(logging.WARNING)
    with _lock:
        if _frozen:
            raise RuntimeError("scheduler.run: scheduler already started")
        scheduler = BackgroundScheduler()
        for name in sorted(_jobs):
            spec, fn = _jobs[name]
            scheduler.add_job(
                _run_job,
                _parse_trigger(spec),
                args=(name, fn),
                id=name,
                max_instances=1,
                coalesce=True,
            )
        _frozen = True

    scheduler.start()
    for name in sorted(_jobs):
        log.info("scheduler job", job=name, spec=_jobs[name][0])
    try:
        stop_event.wait()
    finally:
        scheduler.shutdown(wait=True)
        log.info("scheduler stopped")
