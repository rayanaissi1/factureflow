"""Actions humaines : corriger les données lues, relancer, décider."""

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.exc import IntegrityError

from factureflow.application.intake import InvoiceIntake
from factureflow.application.processing import HUMAN_SOURCE
from factureflow.domain.errors import ConflictError
from factureflow.domain.models import Anomaly, ExtractedInvoice, Severity
from factureflow.domain.policy import ensure_decision_allowed
from factureflow.domain.rules import RuleSettings, run_controls
from factureflow.domain.status import Decision, InvoiceStatus, Role, ensure_transition
from factureflow.infra.db.invoices import InvoiceRepository, store_extraction
from factureflow.infra.db.lookup import ReferenceLookup
from factureflow.infra.db.session import SessionFactory, transaction
from factureflow.infra.db.tables import InvoiceRow, utc_now


@dataclass(frozen=True)
class Actor:
    username: str
    role: Role


class InvoiceReview:
    def __init__(
        self,
        sessions: SessionFactory,
        intake: InvoiceIntake,
        rules: RuleSettings,
        manager_threshold: Decimal,
    ) -> None:
        self._sessions = sessions
        self._intake = intake
        self._rules = rules
        self._manager_threshold = manager_threshold

    def correct(self, invoice_id: str, corrected: ExtractedInvoice, actor: Actor) -> None:
        """Enregistre une correction, puis relance tous les contrôles."""
        with transaction(self._sessions) as session:
            repository = InvoiceRepository(session)
            row = repository.get(invoice_id, lock=True)
            ensure_transition(InvoiceStatus(row.status), InvoiceStatus.RECEIVED)
            changed = _changed_fields(row, corrected)
            store_extraction(row, corrected, f"{HUMAN_SOURCE}:{actor.username}")
            row.corrected_fields = sorted({*row.corrected_fields, *changed})
            _reset(row)
            repository.record(invoice_id, actor.username, "CORRECTED", fields=changed)
        self._intake.submit(invoice_id)

    def retry(self, invoice_id: str, actor: Actor) -> None:
        """Relit le document depuis le début. Les corrections manuelles sont abandonnées."""
        with transaction(self._sessions) as session:
            repository = InvoiceRepository(session)
            row = repository.get(invoice_id, lock=True)
            ensure_transition(InvoiceStatus(row.status), InvoiceStatus.RECEIVED)
            row.extraction = None
            row.extraction_source = None
            row.corrected_fields = []
            _reset(row)
            repository.record(invoice_id, actor.username, "RETRIED")
        self._intake.submit(invoice_id)

    def decide(self, invoice_id: str, decision: Decision, comment: str, actor: Actor) -> None:
        new_problem = False
        try:
            with transaction(self._sessions) as session:
                repository = InvoiceRepository(session)
                row = repository.get(invoice_id, lock=True)
                ensure_transition(InvoiceStatus(row.status), decision.resulting_status)
                if decision is Decision.APPROVE:
                    new_problem = self._refresh_anomalies(ReferenceLookup(session), row)
                if not new_problem:
                    ensure_decision_allowed(
                        decision,
                        role=actor.role,
                        total=row.total,
                        anomalies=[Anomaly.model_validate(item) for item in row.anomalies],
                        comment=comment,
                        manager_threshold=self._manager_threshold,
                    )
                    row.status = decision.resulting_status
                    row.decided_by = actor.username
                    row.decided_at = utc_now()
                    row.decision_comment = comment.strip() or None
                    repository.record(invoice_id, actor.username, decision, comment=comment)
        except IntegrityError as error:
            raise ConflictError(
                "Cette facture vient d'être approuvée sous un autre envoi."
            ) from error
        if new_problem:
            raise ConflictError(
                "La situation a changé depuis l'analyse : une nouvelle anomalie est apparue."
            )

    def _refresh_anomalies(self, lookup: ReferenceLookup, row: InvoiceRow) -> bool:
        """Refait les contrôles juste avant d'approuver.

        Entre l'analyse et la décision, une autre facture a pu solder la même commande. Renvoie
        `True` si une anomalie bloquante que l'utilisateur n'a pas vue est apparue.
        """
        invoice = ExtractedInvoice.model_validate(row.extraction)
        context = lookup.control_context(invoice, exclude_id=row.id)
        current = run_controls(invoice, context, self._rules)
        known = {item["code"] for item in row.anomalies}
        appeared = any(
            anomaly.severity is Severity.BLOCKING and anomaly.code not in known
            for anomaly in current
        )
        if appeared:
            row.anomalies = [anomaly.model_dump(mode="json") for anomaly in current]
        return appeared


def _reset(row: InvoiceRow) -> None:
    row.status = InvoiceStatus.RECEIVED
    row.error = None
    row.anomalies = []
    row.recommendation = None
    row.agent_trace = []


def _changed_fields(row: InvoiceRow, corrected: ExtractedInvoice) -> list[str]:
    before = row.extraction or {}
    after = corrected.model_dump(mode="json")
    return sorted(name for name, value in after.items() if before.get(name) != value)
