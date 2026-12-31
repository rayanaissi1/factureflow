"""Worker Celery : `celery -A factureflow.worker worker --beat`."""

import logging
from functools import lru_cache

from factureflow.bootstrap import Container, build_container
from factureflow.config import get_settings
from factureflow.infra.queues import PROCESS_TASK, build_celery

RECOVERY_TASK = "factureflow.requeue_stuck"
RECOVERY_PERIOD_SECONDS = 120

settings = get_settings()
logging.basicConfig(level=settings.log_level)
app = build_celery(settings.redis_url)
app.conf.beat_schedule = {
    "requeue-stuck": {"task": RECOVERY_TASK, "schedule": RECOVERY_PERIOD_SECONDS}
}


@lru_cache
def container() -> Container:
    """Créé à la première tâche, donc après la duplication des processus par Celery."""
    return build_container(settings)


@app.task(name=PROCESS_TASK)
def process_invoice(invoice_id: str) -> None:
    container().processor.process(invoice_id)


@app.task(name=RECOVERY_TASK)
def requeue_stuck() -> None:
    container().intake.requeue_stuck()
