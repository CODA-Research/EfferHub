"""Administrative routes and utilities."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from ..metrics import MESSAGES_PROCESSED
from ..queues import get_queue
from ..runtime import ensure_ws_listener
from ..schemas import SimulateMessageRequest
from ..security import require_admin_and_csrf, require_admin_session
from ..ws_worker import process_message


logger = logging.getLogger(__name__)

router = APIRouter(tags=["admin"])


@router.get("/healthz")
def healthz() -> JSONResponse:
    return JSONResponse({"status": "ok"})


@router.get("/metrics")
def metrics() -> Response:
    payload = generate_latest()
    return Response(content=payload, media_type=CONTENT_TYPE_LATEST)


@router.post("/simulate", dependencies=[Depends(require_admin_and_csrf)])
def simulate_event(payload: SimulateMessageRequest) -> JSONResponse:
    queue = get_queue()
    ensure_ws_listener(payload.bot_id)
    queue.enqueue(process_message, payload.bot_id, payload.channel_id, payload.text, force_mention=True)
    return JSONResponse({"queued": True})


@router.get("/workers", dependencies=[Depends(require_admin_session)])
def worker_status() -> JSONResponse:
    queue = get_queue()
    jobs = queue.jobs
    summaries = [
        {
            "id": job.id,
            "func_name": job.func_name,
            "status": job.get_status(),
        }
        for job in jobs
    ]
    return JSONResponse({"jobs": summaries})


