"""Accès aux factures et à leur journal d'audit."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import CursorResult, and_, func, or_, select, update
from sqlalchemy.orm import Session

from factureflow.domain.errors import NotFoundError
from factureflow.domain.models import ExtractedInvoice, normalize_identifier
from factureflow.domain.status import InvoiceStatus
from factureflow.infra.db.tables import AuditEventRow, InvoiceRow, LlmCallRow, utc_now


@dataclass(frozen=True)
class Page:
    items: list[InvoiceRow]
    total: int


class InvoiceRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, row: InvoiceRow) -> None:
        self._session.add(row)
        self._session.flush()

    def get(self, invoice_id: str, *, lock: bool = False) -> InvoiceRow:
        row = self._session.get(InvoiceRow, invoice_id, with_for_update=lock or None)
        if row is None:
            raise NotFoundError("Facture introuvable.")
        return row

    def find_by_hash(self, sha256: str) -> InvoiceRow | None:
        return self._session.scalar(select(InvoiceRow).where(InvoiceRow.sha256 == sha256))

    def claim(self, invoice_id: str, stale_after: timedelta) -> datetime | None:
        """Réserve la facture pour un seul worker, en une instruction atomique.

        Une tâche livrée deux fois est ainsi ignorée, et une facture abandonnée par un worker
        arrêté en plein traitement redevient disponible après `stale_after`. L'horodatage renvoyé
        identifie la réservation : le worker le présente pour enregistrer son résultat.
        """
        now = utc_now()
        result = self._session.execute(
            update(InvoiceRow)
            .where(
                InvoiceRow.id == invoice_id,
                or_(
                    InvoiceRow.status == InvoiceStatus.RECEIVED,
                    and_(
                        InvoiceRow.status == InvoiceStatus.PROCESSING,
                        InvoiceRow.processing_started_at < now - stale_after,
                    ),
                ),
            )
            .values(status=InvoiceStatus.PROCESSING, processing_started_at=now, error=None)
            .execution_options(synchronize_session=False)
        )
        assert isinstance(result, CursorResult)  # noqa: S101
        return now if result.rowcount == 1 else None

    def stuck_ids(self, waiting_since: timedelta, stale_after: timedelta) -> list[str]:
        """Factures jamais prises en charge, ou abandonnées en cours de traitement."""
        now = utc_now()
        query = select(InvoiceRow.id).where(
            or_(
                and_(
                    InvoiceRow.status == InvoiceStatus.RECEIVED,
                    InvoiceRow.updated_at < now - waiting_since,
                ),
                and_(
                    InvoiceRow.status == InvoiceStatus.PROCESSING,
                    InvoiceRow.processing_started_at < now - stale_after,
                ),
            )
        )
        return list(self._session.scalars(query))

    def search(
        self, *, status: InvoiceStatus | None, text: str | None, limit: int, offset: int
    ) -> Page:
        query = select(InvoiceRow).where(InvoiceRow.storage_key.is_not(None))
        if status:
            query = query.where(InvoiceRow.status == status)
        if text:
            query = query.where(
                or_(
                    InvoiceRow.invoice_number.icontains(text, autoescape=True),
                    InvoiceRow.supplier_name.icontains(text, autoescape=True),
                    InvoiceRow.po_number.icontains(text, autoescape=True),
                    InvoiceRow.filename.icontains(text, autoescape=True),
                )
            )
        total = self._session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = self._session.scalars(
            query.order_by(InvoiceRow.created_at.desc()).limit(limit).offset(offset)
        )
        return Page(items=list(rows), total=total)

    def record(self, invoice_id: str, actor: str, action: str, **details: Any) -> None:
        self._session.add(
            AuditEventRow(invoice_id=invoice_id, actor=actor, action=action, details=details)
        )

    def history(self, invoice_id: str) -> list[AuditEventRow]:
        query = select(AuditEventRow).where(AuditEventRow.invoice_id == invoice_id)
        return list(self._session.scalars(query.order_by(AuditEventRow.id)))

    def llm_calls(self, invoice_id: str) -> list[LlmCallRow]:
        query = select(LlmCallRow).where(LlmCallRow.invoice_id == invoice_id)
        return list(self._session.scalars(query.order_by(LlmCallRow.id)))


def store_extraction(row: InvoiceRow, invoice: ExtractedInvoice, source: str) -> None:
    """Enregistre l'extraction et met à jour les copies indexées, toujours ensemble."""
    row.extraction = invoice.model_dump(mode="json")
    row.extraction_source = source
    row.supplier_ice = _clip(invoice.supplier_ice, 40)
    row.supplier_name = _clip(invoice.supplier_name, 200)
    row.invoice_number = _clip(invoice.invoice_number, 80)
    row.invoice_number_key = _clip(normalize_identifier(invoice.invoice_number), 80)
    row.po_number = _clip(invoice.po_number, 80)
    row.po_number_key = _clip(normalize_identifier(invoice.po_number), 80)
    row.issue_date = invoice.issue_date
    row.total = invoice.total


def _clip(value: str | None, length: int) -> str | None:
    """Un texte lu sur un document n'a pas de longueur garantie, une colonne si."""
    return value[:length] if value else None
