"""Runtime helpers for coordinating background workers."""

from __future__ import annotations

import logging

from rq.job import Job

from .queues import get_queue
from .ws_worker import run_websocket_listener


logger = logging.getLogger(__name__)


def ensure_ws_listener(bot_id: int) -> None:
    queue = get_queue()
    job_id = f"ws-listener-{bot_id}"
    job: Job | None = queue.fetch_job(job_id)
    if job and not job.is_finished and not job.is_failed:
        logger.debug("Websocket listener already active for bot %s", bot_id)
        return
    queue.enqueue(
        run_websocket_listener,
        args=(bot_id,),
        job_id=job_id,
        job_timeout=86400,
        result_ttl=0,
        failure_ttl=300,
    )


