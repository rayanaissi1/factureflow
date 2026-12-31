"""Deux façons d'exécuter le traitement hors de la requête HTTP."""

import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from celery import Celery

logger = logging.getLogger(__name__)

PROCESS_TASK = "factureflow.process_invoice"


class InlineQueue:
    """Quelques threads dans le processus de l'API : suffisant sur un poste de développement."""

    def __init__(self, process: Callable[[str], None], max_workers: int = 2) -> None:
        self._process = process
        self._executor = ThreadPoolExecutor(max_workers, thread_name_prefix="factureflow")

    def enqueue(self, invoice_id: str) -> None:
        self._executor.submit(self._process, invoice_id).add_done_callback(_log_failure)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=True, cancel_futures=True)


class CeleryQueue:
    """Dépose la tâche dans Redis. Un worker séparé la traite."""

    def __init__(self, app: Celery) -> None:
        self._app = app

    def enqueue(self, invoice_id: str) -> None:
        self._app.send_task(PROCESS_TASK, args=[invoice_id])


def build_celery(redis_url: str) -> Celery:
    app = Celery("factureflow", broker=redis_url)
    app.conf.update(
        task_ignore_result=True,
        # La tâche n'est acquittée qu'une fois finie : l'arrêt d'un worker ne la perd pas.
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        broker_transport_options={"visibility_timeout": 3600},
        # Redis arrêté : échouer vite, la facture sera reprise par la tâche périodique.
        task_publish_retry_policy={"max_retries": 2, "interval_start": 0.2},
    )
    return app


def _log_failure(future: Future[None]) -> None:
    if not future.cancelled() and (error := future.exception()):
        logger.error("Échec d'un traitement en arrière-plan", exc_info=error)
