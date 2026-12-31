"""Lecture des données de référence : fournisseurs, commandes, réceptions, historique.

Ce module ne contient que des `SELECT`. Il alimente les règles et les outils MCP de l'agent.
"""

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from factureflow.domain.models import (
    ControlContext,
    ExtractedInvoice,
    OrderLine,
    PastInvoice,
    PurchaseOrder,
    Supplier,
    normalize_identifier,
)
from factureflow.domain.rules import find_order_line
from factureflow.domain.status import InvoiceStatus
from factureflow.infra.db.tables import InvoiceRow, PurchaseOrderRow, SupplierRow

# Seules ces factures comptent comme déjà enregistrées. Celles en cours de traitement sont exclues :
# l'agent verrait sinon la facture qu'il examine comme son propre doublon. Les croisements entre
# factures traitées en même temps sont rattrapés par le contrôle refait à l'approbation.
_COUNTED = (InvoiceStatus.AWAITING_REVIEW, InvoiceStatus.APPROVED)


class ReferenceLookup:
    def __init__(self, session: Session) -> None:
        self._session = session

    def supplier(self, ice: str | None) -> Supplier | None:
        if not ice:
            return None
        row = self._session.scalar(select(SupplierRow).where(SupplierRow.ice == ice.strip()))
        return _to_supplier(row) if row else None

    def suppliers_named(self, fragment: str, limit: int = 5) -> list[Supplier]:
        pattern = SupplierRow.name.icontains(fragment.strip(), autoescape=True)
        return [
            _to_supplier(row)
            for row in self._session.scalars(select(SupplierRow).where(pattern).limit(limit))
        ]

    def order_row(self, number: str | None) -> PurchaseOrderRow | None:
        key = normalize_identifier(number)
        if not key:
            return None
        return self._session.scalar(
            select(PurchaseOrderRow).where(PurchaseOrderRow.number_key == key)
        )

    def order_rows_for(self, supplier_ice: str, limit: int = 10) -> list[PurchaseOrderRow]:
        query = (
            select(PurchaseOrderRow)
            .join(SupplierRow)
            .where(SupplierRow.ice == supplier_ice.strip())
            .order_by(PurchaseOrderRow.ordered_on.desc())
            .limit(limit)
        )
        return list(self._session.scalars(query))

    def past_invoices(
        self,
        supplier_ice: str | None,
        *,
        exclude_id: str | None = None,
        number: str | None = None,
        limit: int = 200,
    ) -> list[PastInvoice]:
        if not supplier_ice:
            return []
        query = select(InvoiceRow).where(
            InvoiceRow.supplier_ice == supplier_ice.strip(),
            InvoiceRow.invoice_number.is_not(None),
            InvoiceRow.status.in_(_COUNTED),
            InvoiceRow.id != (exclude_id or ""),
        )
        if number:
            query = query.where(InvoiceRow.invoice_number_key == normalize_identifier(number))
        query = query.order_by(InvoiceRow.issue_date.desc()).limit(limit)
        return [
            PastInvoice(
                invoice_number=row.invoice_number or "",
                issue_date=row.issue_date,
                total=row.total,
                po_number=row.po_number,
                status=row.status,
            )
            for row in self._session.scalars(query)
        ]

    def already_invoiced(
        self, order: PurchaseOrderRow, *, exclude_id: str | None = None
    ) -> dict[str, Decimal]:
        """Quantités déjà facturées sur une commande, par article."""
        rows = self._session.scalars(
            select(InvoiceRow).where(
                InvoiceRow.po_number_key == order.number_key,
                InvoiceRow.supplier_ice == order.supplier.ice,
                InvoiceRow.status.in_(_COUNTED),
                InvoiceRow.id != (exclude_id or ""),
            )
        )
        order_lines = to_purchase_order(order).lines
        quantities: dict[str, Decimal] = defaultdict(Decimal)
        for row in rows:
            if not row.extraction:
                continue
            for line in ExtractedInvoice.model_validate(row.extraction).lines:
                if matched := find_order_line(line, order_lines):
                    quantities[matched.sku] += line.quantity
        return dict(quantities)

    def control_context(
        self, invoice: ExtractedInvoice, *, exclude_id: str | None = None
    ) -> ControlContext:
        order = self.order_row(invoice.po_number)
        return ControlContext(
            supplier=self.supplier(invoice.supplier_ice),
            purchase_order=to_purchase_order(order) if order else None,
            received=received_quantities(order) if order else {},
            already_invoiced=self.already_invoiced(order, exclude_id=exclude_id) if order else {},
            past_invoices=self.past_invoices(invoice.supplier_ice, exclude_id=exclude_id),
        )


def received_quantities(order: PurchaseOrderRow) -> dict[str, Decimal]:
    received: dict[str, Decimal] = defaultdict(Decimal)
    for receipt in order.receipts:
        for line in receipt.lines:
            received[line.sku] += line.quantity
    return dict(received)


def to_purchase_order(row: PurchaseOrderRow) -> PurchaseOrder:
    return PurchaseOrder(
        number=row.number,
        supplier_ice=row.supplier.ice,
        lines=[
            OrderLine(
                sku=line.sku,
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
            )
            for line in row.lines
        ],
    )


def _to_supplier(row: SupplierRow) -> Supplier:
    return Supplier(ice=row.ice, name=row.name, rib=row.rib, email=row.email)
