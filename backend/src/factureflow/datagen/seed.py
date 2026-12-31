"""Chargement du référentiel fictif et des comptes de démonstration."""

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from factureflow.datagen.catalog import SUPPLIERS
from factureflow.datagen.scenarios import Case, OrderSpec
from factureflow.domain.models import ExtractedInvoice, normalize_identifier
from factureflow.domain.status import InvoiceStatus, Role
from factureflow.infra.db.invoices import store_extraction
from factureflow.infra.db.tables import (
    GoodsReceiptLineRow,
    GoodsReceiptRow,
    InvoiceRow,
    PurchaseOrderLineRow,
    PurchaseOrderRow,
    SupplierRow,
    UserRow,
)
from factureflow.infra.security import hash_password

DEMO_PASSWORD = "demo-factureflow"  # noqa: S105 - compte fictif, refusé en production
DEMO_USERS = [
    ("comptable", "Compte démo comptable", Role.ACCOUNTANT),
    ("responsable", "Compte démo responsable", Role.MANAGER),
]


def seed_users(session: Session) -> None:
    existing = set(session.scalars(select(UserRow.username)))
    for username, full_name, role in DEMO_USERS:
        if username not in existing:
            session.add(
                UserRow(
                    username=username,
                    full_name=full_name,
                    role=role,
                    password_hash=hash_password(DEMO_PASSWORD),
                )
            )


def seed_reference_data(session: Session, cases: Iterable[Case]) -> None:
    """Ajoute les données manquantes. Peut être relancé sans créer de doublon."""
    suppliers = {row.ice: row for row in session.scalars(select(SupplierRow))}
    for profile in SUPPLIERS:
        if profile.ice not in suppliers:
            row = SupplierRow(
                ice=profile.ice, name=profile.name, rib=profile.rib, email=profile.email
            )
            session.add(row)
            suppliers[profile.ice] = row
    known_orders = set(session.scalars(select(PurchaseOrderRow.number)))
    for case in cases:
        if case.order is None or case.order.number in known_orders:
            continue
        session.add(_order_row(case.order, suppliers[case.order.supplier_ice]))
        if case.history:
            session.add(_approved_invoice(case.history))
    session.flush()


def _order_row(order: OrderSpec, supplier: SupplierRow) -> PurchaseOrderRow:
    return PurchaseOrderRow(
        number=order.number,
        number_key=normalize_identifier(order.number),
        supplier=supplier,
        ordered_on=order.ordered_on,
        lines=[
            PurchaseOrderLineRow(
                sku=line.sku,
                description=line.description,
                quantity=line.ordered,
                unit_price=line.unit_price,
                vat_rate=line.vat_rate,
            )
            for line in order.lines
        ],
        receipts=[
            GoodsReceiptRow(
                number=order.number.replace("BC", "BR"),
                received_on=order.received_on,
                lines=[
                    GoodsReceiptLineRow(sku=line.sku, quantity=line.received)
                    for line in order.lines
                ],
            )
        ],
    )


def _approved_invoice(invoice: ExtractedInvoice) -> InvoiceRow:
    row = InvoiceRow(
        filename=f"{invoice.invoice_number}.pdf",
        uploaded_by="import",
        status=InvoiceStatus.APPROVED,
        decided_by="import",
    )
    store_extraction(row, invoice, "import")
    return row
