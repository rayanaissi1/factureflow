"""Objets métier, indépendants de la base, de l'API et des modèles de langage."""

import re
import unicodedata
from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


def normalize_identifier(value: str | None) -> str:
    """Compare « FA-2026/001 » et « fa 2026 001 » comme un même identifiant."""
    if not value:
        return ""
    return re.sub(r"[^0-9A-Z]", "", unicodedata.normalize("NFKC", value).upper())


MAX_AMOUNT = Decimal("99999999999")


class Language(StrEnum):
    FRENCH = "fr"
    ARABIC = "ar"


class InvoiceLine(BaseModel):
    reference: str | None = None
    description: str = ""
    quantity: Decimal = Field(ge=0, le=MAX_AMOUNT)
    unit_price: Decimal = Field(ge=0, le=MAX_AMOUNT)
    vat_rate: Decimal = Field(ge=0, le=100)
    line_total: Decimal = Field(ge=0, le=MAX_AMOUNT)


class ExtractedInvoice(BaseModel):
    """Contenu lu sur une facture. Un champ illisible vaut `None`, il n'est jamais deviné."""

    model_config = ConfigDict(str_strip_whitespace=True)

    language: Language = Language.FRENCH
    invoice_number: str | None = None
    supplier_name: str | None = None
    supplier_ice: str | None = None
    supplier_rib: str | None = None
    issue_date: date | None = None
    due_date: date | None = None
    po_number: str | None = None
    currency: str = "MAD"
    lines: list[InvoiceLine] = Field(default_factory=list, max_length=200)
    subtotal: Decimal | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    vat_total: Decimal | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    total: Decimal | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    notes: str | None = None


class Supplier(BaseModel):
    ice: str
    name: str
    rib: str
    email: str


class OrderLine(BaseModel):
    sku: str
    description: str
    quantity: Decimal
    unit_price: Decimal


class PurchaseOrder(BaseModel):
    number: str
    supplier_ice: str
    lines: list[OrderLine]


class PastInvoice(BaseModel):
    invoice_number: str
    issue_date: date | None
    total: Decimal | None
    po_number: str | None
    status: str


class ControlContext(BaseModel):
    """Données internes nécessaires au rapprochement commande, réception et facture."""

    supplier: Supplier | None = None
    purchase_order: PurchaseOrder | None = None
    received: dict[str, Decimal] = Field(default_factory=dict)
    already_invoiced: dict[str, Decimal] = Field(default_factory=dict)
    past_invoices: list[PastInvoice] = Field(default_factory=list)


class Severity(StrEnum):
    BLOCKING = "BLOCKING"
    WARNING = "WARNING"


class AnomalyCode(StrEnum):
    MISSING_FIELD = "MISSING_FIELD"
    LINE_TOTAL_MISMATCH = "LINE_TOTAL_MISMATCH"
    SUBTOTAL_MISMATCH = "SUBTOTAL_MISMATCH"
    VAT_MISMATCH = "VAT_MISMATCH"
    TOTAL_MISMATCH = "TOTAL_MISMATCH"
    UNUSUAL_VAT_RATE = "UNUSUAL_VAT_RATE"
    INVALID_ICE = "INVALID_ICE"
    INVALID_DATES = "INVALID_DATES"
    UNKNOWN_SUPPLIER = "UNKNOWN_SUPPLIER"
    BANK_ACCOUNT_CHANGED = "BANK_ACCOUNT_CHANGED"
    BANK_ACCOUNT_UNCLEAR = "BANK_ACCOUNT_UNCLEAR"
    DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
    PROBABLE_DUPLICATE = "PROBABLE_DUPLICATE"
    PO_MISSING = "PO_MISSING"
    PO_NOT_FOUND = "PO_NOT_FOUND"
    PO_SUPPLIER_MISMATCH = "PO_SUPPLIER_MISMATCH"
    ITEM_NOT_ORDERED = "ITEM_NOT_ORDERED"
    PRICE_MISMATCH = "PRICE_MISMATCH"
    QUANTITY_EXCEEDS_RECEIVED = "QUANTITY_EXCEEDS_RECEIVED"
    SUSPICIOUS_CONTENT = "SUSPICIOUS_CONTENT"


class Anomaly(BaseModel):
    code: AnomalyCode
    severity: Severity
    message: str
    expected: str | None = None
    actual: str | None = None
    impact: Decimal | None = Field(default=None, description="Écart en faveur du fournisseur")


class RecommendedAction(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    REQUEST_CORRECTION = "REQUEST_CORRECTION"
    ESCALATE = "ESCALATE"


class Evidence(BaseModel):
    source: str = Field(description="Nom de l'outil consulté, ou « facture »")
    finding: str = Field(description="Fait constaté dans cette source")


class EmailDraft(BaseModel):
    subject: str
    body: str


class RecommendationOrigin(StrEnum):
    RULES = "RULES"
    AGENT = "AGENT"
    FALLBACK = "FALLBACK"


class Recommendation(BaseModel):
    action: RecommendedAction
    summary: str
    root_cause: str
    evidence: list[Evidence] = Field(default_factory=list)
    email_draft: EmailDraft | None = None
    origin: RecommendationOrigin = RecommendationOrigin.AGENT
    guardrail_notes: list[str] = Field(default_factory=list)
    # Action voulue par l'agent, si un garde-fou l'a remplacée.
    overridden_action: RecommendedAction | None = None
