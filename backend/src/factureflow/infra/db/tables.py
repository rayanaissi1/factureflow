"""Schéma relationnel."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from factureflow.domain.status import InvoiceStatus

Money = Numeric(14, 2)
Quantity = Numeric(14, 3)
Rate = Numeric(5, 2)


class UtcDateTime(TypeDecorator[datetime]):
    """Rend toujours des dates avec fuseau : SQLite, lui, l'oublie."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return value.astimezone(UTC) if value else None

    def process_result_value(self, value: Any, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    full_name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(255))


class SupplierRow(Base):
    __tablename__ = "suppliers"

    id: Mapped[int] = mapped_column(primary_key=True)
    ice: Mapped[str] = mapped_column(String(15), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    rib: Mapped[str] = mapped_column(String(34))
    email: Mapped[str] = mapped_column(String(160))


class PurchaseOrderRow(Base):
    __tablename__ = "purchase_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(40), unique=True)
    # Forme normalisée : retrouve « BC-2026-0042 » même imprimé « BC 2026/0042 ».
    number_key: Mapped[str] = mapped_column(String(40), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    ordered_on: Mapped[date]

    supplier: Mapped[SupplierRow] = relationship(lazy="joined")
    lines: Mapped[list["PurchaseOrderLineRow"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan"
    )
    receipts: Mapped[list["GoodsReceiptRow"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan"
    )


class PurchaseOrderLineRow(Base):
    __tablename__ = "purchase_order_lines"
    __table_args__ = (UniqueConstraint("purchase_order_id", "sku"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"))
    sku: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[Decimal] = mapped_column(Quantity)
    unit_price: Mapped[Decimal] = mapped_column(Money)
    vat_rate: Mapped[Decimal] = mapped_column(Rate)


class GoodsReceiptRow(Base):
    __tablename__ = "goods_receipts"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(40), unique=True)
    purchase_order_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"), index=True)
    received_on: Mapped[date]

    lines: Mapped[list["GoodsReceiptLineRow"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan"
    )


class GoodsReceiptLineRow(Base):
    __tablename__ = "goods_receipt_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    goods_receipt_id: Mapped[int] = mapped_column(ForeignKey("goods_receipts.id"), index=True)
    sku: Mapped[str] = mapped_column(String(40))
    quantity: Mapped[Decimal] = mapped_column(Quantity)


class InvoiceRow(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        # Dernier rempart contre un double paiement, même si deux approbations se croisent.
        Index(
            "uq_invoices_approved_supplier_number",
            "supplier_ice",
            "invoice_number_key",
            unique=True,
            sqlite_where=text("status = 'APPROVED'"),
            postgresql_where=text("status = 'APPROVED'"),
        ),
        Index("ix_invoices_status_created_at", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    status: Mapped[str] = mapped_column(String(30), default=InvoiceStatus.RECEIVED)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now, onupdate=utc_now)
    processing_started_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    processed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    error: Mapped[str | None] = mapped_column(Text)

    # Document d'origine. Vide pour l'historique importé.
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str | None] = mapped_column(String(60))
    storage_key: Mapped[str | None] = mapped_column(String(80))
    sha256: Mapped[str | None] = mapped_column(String(64), unique=True)
    uploaded_by: Mapped[str] = mapped_column(String(80))

    # Résultats du traitement
    extraction: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    extraction_source: Mapped[str | None] = mapped_column(String(80))
    corrected_fields: Mapped[list[str]] = mapped_column(JSON, default=list)
    anomalies: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    recommendation: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    agent_trace: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)

    # Copies indexées des champs extraits, pour la recherche et les rapprochements.
    supplier_ice: Mapped[str | None] = mapped_column(String(40), index=True)
    supplier_name: Mapped[str | None] = mapped_column(String(200))
    invoice_number: Mapped[str | None] = mapped_column(String(80))
    invoice_number_key: Mapped[str | None] = mapped_column(String(80))
    po_number: Mapped[str | None] = mapped_column(String(80))
    po_number_key: Mapped[str | None] = mapped_column(String(80), index=True)
    issue_date: Mapped[date | None]
    total: Mapped[Decimal | None] = mapped_column(Money)

    # Décision humaine
    decided_by: Mapped[str | None] = mapped_column(String(80))
    decided_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    decision_comment: Mapped[str | None] = mapped_column(Text)


class AuditEventRow(Base):
    """Journal en ajout seul : aucune fonction du projet ne modifie ni n'efface une ligne."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(60))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class LlmCallRow(Base):
    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    step: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(120))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    latency_ms: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
