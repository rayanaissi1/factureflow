"""Assemblage de l'application : le seul endroit qui relie les interfaces aux implémentations."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from factureflow.agent.investigator import LangGraphInvestigator, http_tools, in_memory_tools
from factureflow.application.intake import InvoiceIntake
from factureflow.application.ports import DocumentStorage, ProcessingQueue
from factureflow.application.processing import InvoiceProcessor
from factureflow.application.review import InvoiceReview
from factureflow.config import McpTransport, QueueBackend, Settings
from factureflow.domain.rules import RuleSettings
from factureflow.infra.db.session import SessionFactory, build_session_factory, read_only_url
from factureflow.infra.llm.factory import build_chat_model, build_extractor
from factureflow.infra.queues import CeleryQueue, InlineQueue, build_celery
from factureflow.infra.storage import LocalStorage
from factureflow.mcp_server import build_server

QueueFactory = Callable[[InvoiceProcessor], ProcessingQueue]


@dataclass(frozen=True)
class Container:
    settings: Settings
    sessions: SessionFactory
    storage: DocumentStorage
    processor: InvoiceProcessor
    queue: ProcessingQueue
    intake: InvoiceIntake
    review: InvoiceReview

    def close(self) -> None:
        if isinstance(self.queue, InlineQueue):
            self.queue.shutdown()
        self.sessions.kw["bind"].dispose()


def build_container(settings: Settings, queue_factory: QueueFactory | None = None) -> Container:
    sessions = build_session_factory(settings.database_url)
    storage = LocalStorage(settings.storage_dir)
    rules = rule_settings(settings)
    stale_after = timedelta(minutes=settings.stale_processing_minutes)
    processor = InvoiceProcessor(
        sessions=sessions,
        storage=storage,
        extractor=build_extractor(settings),
        investigator=build_investigator(settings),
        rules=rules,
        stale_after=stale_after,
    )
    queue = (queue_factory or _queue_factory(settings))(processor)
    intake = InvoiceIntake(sessions, storage, queue, settings.max_upload_bytes, stale_after)
    review = InvoiceReview(sessions, intake, rules, settings.manager_approval_threshold)
    return Container(settings, sessions, storage, processor, queue, intake, review)


def build_investigator(settings: Settings) -> LangGraphInvestigator:
    model, model_name = build_chat_model(settings)
    if settings.mcp_transport is McpTransport.HTTP:
        tools = http_tools(settings.mcp_url)
    else:
        url = settings.mcp_database_url or read_only_url(settings.database_url)
        tools = in_memory_tools(build_server(build_session_factory(url)))
    return LangGraphInvestigator(
        model,
        tools,
        model_name=model_name,
        max_steps=settings.agent_max_steps,
        callbacks=_tracing_callbacks(settings),
    )


def rule_settings(settings: Settings) -> RuleSettings:
    return RuleSettings(
        amount_tolerance=settings.amount_tolerance,
        price_tolerance_ratio=settings.price_tolerance_ratio,
        allowed_vat_rates=settings.allowed_vat_rates,
    )


def _queue_factory(settings: Settings) -> QueueFactory:
    if settings.queue_backend is QueueBackend.CELERY:
        return lambda _: CeleryQueue(build_celery(settings.redis_url))
    return lambda processor: InlineQueue(processor.process)


def _tracing_callbacks(settings: Settings) -> list[Any]:
    """Langfuse est facultatif : `pip install factureflow[langfuse]` et ses variables LANGFUSE_*."""
    if not settings.langfuse_enabled:
        return []
    from langfuse.langchain import CallbackHandler

    return [CallbackHandler()]
