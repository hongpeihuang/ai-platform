"""轻量任务队列：线程池执行文档/分析任务。

MVP 的单机实现：进程内 ThreadPoolExecutor，服务重启后未完成任务会标记为中断。
扩容时保持 `submit_job(job_id)` 接口不变，把实现替换为 Redis/RQ 或 Celery 即可。
"""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from ..config import JOB_WORKERS
from .skill_runtime import run_job_sync

logger = logging.getLogger(__name__)

_executor: ThreadPoolExecutor | None = None
_lock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    """惰性创建线程池；服务重启（或测试中重建应用）后可自动恢复。"""
    global _executor
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=JOB_WORKERS, thread_name_prefix="ai-job")
        return _executor


def _safe_run(job_id: int) -> None:
    try:
        run_job_sync(job_id)
    except Exception:  # noqa: BLE001 - 最后一层保护，防止线程异常退出无日志
        logger.exception("后台任务线程异常 job_id=%s", job_id)


def submit_job(job_id: int) -> None:
    """提交任务到后台线程池；接口立即返回，任务状态通过 jobs 表轮询。"""
    _get_executor().submit(_safe_run, job_id)


def shutdown_jobs() -> None:
    """应用关闭时停止线程池。未完成任务由启动时的恢复逻辑标记为失败。"""
    global _executor
    with _lock:
        if _executor is not None:
            _executor.shutdown(wait=False, cancel_futures=True)
            _executor = None
