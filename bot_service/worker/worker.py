"""RQ worker entrypoint."""

from __future__ import annotations

import logging

from rq import Worker

from ..app.config import get_settings
from ..app.queues import get_queue, get_redis

# Provide backwards-compatible module path for jobs enqueued as "app.*"
# when the service ran before being packaged as "bot_service.app".
try:  # pragma: no cover - defensive aliasing for existing jobs
    import bot_service.app as _app_module
    import bot_service.app.ws_worker as _ws_worker_module
    import bot_service.app.posts as _posts_module
    import bot_service.app.rag.store as _rag_store_module

    import sys

    sys.modules.setdefault("app", _app_module)
    sys.modules.setdefault("app.ws_worker", _ws_worker_module)
    sys.modules.setdefault("app.posts", _posts_module)
    sys.modules.setdefault("app.rag.store", _rag_store_module)
except Exception:  # pragma: no cover - aliasing best effort
    pass


logging.basicConfig(level=logging.INFO)


def main() -> None:
    settings = get_settings()
    redis_conn = get_redis()
    queue = get_queue()
    worker = Worker([queue], connection=redis_conn)
    worker.work()


if __name__ == "__main__":
    main()


