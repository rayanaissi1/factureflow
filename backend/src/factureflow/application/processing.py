"""Traitement d'une facture : lire, contrôler, enquêter si besoin, puis attendre un humain."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from factureflow.application.ports import (
    Document,
    DocumentStorage,
    ExtractionResult,
    Investigation,
    Investigator,
    InvoiceExtractor,
    LlmUsage,
)
from factureflow.domain.errors import ExtractionError
from factureflow.domain.models import Anomaly, ExtractedInvoice
from factureflow.domain.policy import clean_invoice_recommendation, fallback_recommendation
from factureflow.domain.rules import RuleSettings, run_controls
from factureflow.domain.status import InvoiceStatus, ensure_transition
from factureflow.infra.db.invoices import InvoiceRepository, store_extraction
from factureflow.infra.db.lookup import ReferenceLookup
from factureflow.infra.db.session import SessionFactory, transaction
from factureflow.infra.db.tables import InvoiceRow, LlmCallRow, utc_now

logger = logging.getLogger(__name__)

SYSTEM_ACTOR = "système"
HUMAN_SOURCE = "human"


@dataclass(frozen=True)
class _Outcome:
    extraction: ExtractionResult
    anomalies: list[Anomaly]
    investigation: Investigation


class InvoiceProcessor:
    """Aucune transaction ne reste ouverte pendant un appel à un modèle, qui peut être long."""

    def __init__(
        self,
        sessions: SessionFactory,
        storage: DocumentStorage,
        extractor: InvoiceExtractor,
        investigator: Investigator,
        rules: RuleSettings,
        stale_after: timedelta,
    ) -> None:
        self._sessions = sessions
        self._storage = storage
        self._extractor = extractor
        self._investigator = investigator
        self._rules = rules
        self._stale_after = stale_after

    def process(self, invoice_id: str) -> None:
        with transaction(self._sessions) as session:
            claim = InvoiceRepository(session).claim(invoice_id, self._stale_after)
        if claim is None:
            logger.info("Facture %s déjà prise en charge, tâche ignorée", invoice_id)
            return
        try:
            outcome = self._run(invoice_id)
        except ExtractionError as error:
            self._fail(invoice_id, claim, str(error))
        except Exception:
            logger.exception("Erreur inattendue pendant le traitement de %s", invoice_id)
            self._fail(invoice_id, claim, "Erreur interne pendant le traitement.")
        else:
            self._save(invoice_id, claim, outcome)

    def _run(self, invoice_id: str) -> _Outcome:
        extraction = self._extract(invoice_id)
        invoice = extraction.invoice
        with self._sessions() as session:
            context = ReferenceLookup(session).control_context(invoice, exclude_id=invoice_id)
        anomalies = run_controls(invoice, context, self._rules)
        return _Outcome(extraction, anomalies, self._investigate(invoice, anomalies))

    def _extract(self, invoice_id: str) -> ExtractionResult:
        with self._sessions() as session:
            row = InvoiceRepository(session).get(invoice_id)
        source = row.extraction_source or ""
        if row.extraction and source.startswith(HUMAN_SOURCE):
            return ExtractionResult(ExtractedInvoice.model_validate(row.extraction), source)
        if row.storage_key is None or row.content_type is None:
            raise ExtractionError("Aucun document n'est associé à cette facture.")
        return self._extractor.extract(
            Document(self._storage.load(row.storage_key), row.content_type)
        )

    def _investigate(self, invoice: ExtractedInvoice, anomalies: list[Anomaly]) -> Investigation:
        if not anomalies:
            # Une facture conforme ne coûte aucun appel d'agent.
            return Investigation(clean_invoice_recommendation())
        try:
            return self._investigator.investigate(invoice, anomalies)
        except Exception as error:
            # L'agent est un confort : sa panne ne doit pas cacher les anomalies au comptable.
            logger.exception("L'enquête a échoué")
            reason = f"Agent indisponible ({type(error).__name__})."
            return Investigation(fallback_recommendation(reason))

    def _save(self, invoice_id: str, claim: datetime, outcome: _Outcome) -> None:
        def write(row: InvoiceRow) -> None:
            store_extraction(row, outcome.extraction.invoice, outcome.extraction.source)
            row.anomalies = [anomaly.model_dump(mode="json") for anomaly in outcome.anomalies]
            row.recommendation = outcome.investigation.recommendation.model_dump(mode="json")
            row.agent_trace = outcome.investigation.trace

        usages = [outcome.extraction.usage, *outcome.investigation.usages]
        self._finish(
            invoice_id,
            claim,
            InvoiceStatus.AWAITING_REVIEW,
            write,
            usages=[usage for usage in usages if usage],
            details={
                "anomalies": [anomaly.code for anomaly in outcome.anomalies],
                "recommendation": outcome.investigation.recommendation.action,
            },
        )

    def _fail(self, invoice_id: str, claim: datetime, message: str) -> None:
        def write(row: InvoiceRow) -> None:
            row.error = message

        self._finish(invoice_id, claim, InvoiceStatus.FAILED, write, details={"error": message})

    def _finish(
        self,
        invoice_id: str,
        claim: datetime,
        status: InvoiceStatus,
        write: Callable[[InvoiceRow], None],
        *,
        details: dict[str, object],
        usages: list[LlmUsage] | None = None,
    ) -> None:
        with transaction(self._sessions) as session:
            repository = InvoiceRepository(session)
            row = repository.get(invoice_id, lock=True)
            if row.status != InvoiceStatus.PROCESSING or row.processing_started_at != claim:
                logger.warning("Résultat périmé ignoré pour la facture %s", invoice_id)
                return
            ensure_transition(InvoiceStatus(row.status), status)
            write(row)
            row.status = status
            row.processed_at = utc_now()
            repository.record(invoice_id, SYSTEM_ACTOR, status, **details)
            session.add_all(_to_row(invoice_id, usage) for usage in usages or [])


def _to_row(invoice_id: str, usage: LlmUsage) -> LlmCallRow:
    return LlmCallRow(
        invoice_id=invoice_id,
        step=usage.step,
        model=usage.model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        latency_ms=usage.latency_ms,
        cost_usd=usage.cost_usd,
    )
