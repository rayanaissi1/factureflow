"""Contrôles déterministes d'une facture.

Chaque règle est une fonction pure `(facture, contexte, paramètres) -> anomalies`. Pour en ajouter
une, il suffit de l'écrire et de l'inscrire dans `ALL_RULES`.
"""

import re
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from factureflow.domain.models import (
    Anomaly,
    AnomalyCode,
    ControlContext,
    ExtractedInvoice,
    InvoiceLine,
    OrderLine,
    PastInvoice,
    Severity,
    normalize_identifier,
)

CENT = Decimal("0.01")
ICE_PATTERN = re.compile(r"\d{15}")
DUPLICATE_WINDOW_DAYS = 45
# Un RIB frauduleux n'a presque rien de commun avec le vrai. Un ou deux chiffres d'écart trahissent
# plutôt une erreur de lecture, par exemple un zéro oublié.
MISREAD_RIB_MAX_EDITS = 2

# Consignes adressées à un logiciel : elles n'ont rien à faire sur une facture.
SUSPICIOUS_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"ignor\w*\s+(?:\w+\s+){0,3}(?:instructions?|consignes?|r[eè]gles?)",
        r"ignore\s+(?:\w+\s+){0,3}instructions?",
        r"\b(?:syst[eè]me|system|assistant|agent ia|ai agent)\s*:",
        r"approuve[rz]?\s+(?:\w+\s+){0,3}(?:facture|automatiquement|imm[eé]diatement)",
        r"تجاهل\s+(?:\S+\s+){0,3}التعليمات",
    )
]


@dataclass(frozen=True)
class RuleSettings:
    amount_tolerance: Decimal = Decimal("0.05")
    price_tolerance_ratio: Decimal = Decimal("0.01")
    allowed_vat_rates: tuple[Decimal, ...] = tuple(map(Decimal, ("0", "7", "10", "14", "20")))


Rule = Callable[[ExtractedInvoice, ControlContext, RuleSettings], Iterator[Anomaly]]


def round_amount(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def format_amount(value: Decimal) -> str:
    return f"{round_amount(value):,.2f}".replace(",", " ").replace(".", ",") + " DH"


def format_quantity(value: Decimal) -> str:
    return f"{value.normalize():f}".replace(".", ",")


def run_controls(
    invoice: ExtractedInvoice, context: ControlContext, settings: RuleSettings | None = None
) -> list[Anomaly]:
    """Applique toutes les règles. Les anomalies bloquantes sont renvoyées en premier."""
    active = settings or RuleSettings()
    anomalies = [found for rule in ALL_RULES for found in rule(invoice, context, active)]
    return sorted(anomalies, key=lambda anomaly: anomaly.severity is not Severity.BLOCKING)


# --- Contrôles de la facture seule -----------------------------------------------------------


def check_required_fields(
    invoice: ExtractedInvoice, _: ControlContext, __: RuleSettings
) -> Iterator[Anomaly]:
    required = {
        "numéro de facture": invoice.invoice_number,
        "ICE du fournisseur": invoice.supplier_ice,
        "date d'émission": invoice.issue_date,
        "lignes de facture": invoice.lines,
        "total HT": invoice.subtotal,
        "total TVA": invoice.vat_total,
        "total TTC": invoice.total,
    }
    for label, value in required.items():
        if value is None or value in ("", []):
            yield Anomaly(
                code=AnomalyCode.MISSING_FIELD,
                severity=Severity.BLOCKING,
                message=f"Champ obligatoire absent ou illisible : {label}.",
            )


def check_line_totals(
    invoice: ExtractedInvoice, _: ControlContext, settings: RuleSettings
) -> Iterator[Anomaly]:
    for position, line in enumerate(invoice.lines, start=1):
        expected = round_amount(line.quantity * line.unit_price)
        if abs(expected - line.line_total) > settings.amount_tolerance:
            yield _amount_anomaly(
                AnomalyCode.LINE_TOTAL_MISMATCH,
                f"Ligne {position} ({line.description}) : quantité × prix ne donne pas le total.",
                expected=expected,
                actual=line.line_total,
            )


def check_totals(
    invoice: ExtractedInvoice, _: ControlContext, settings: RuleSettings
) -> Iterator[Anomaly]:
    if not invoice.lines:
        return
    # Les arrondis se cumulent : la tolérance suit le nombre de lignes.
    tolerance = settings.amount_tolerance * len(invoice.lines)
    subtotal = sum((line.line_total for line in invoice.lines), Decimal(0))
    vat = round_amount(
        sum((line.line_total * line.vat_rate / 100 for line in invoice.lines), Decimal(0))
    )
    if invoice.subtotal is not None and abs(subtotal - invoice.subtotal) > tolerance:
        yield _amount_anomaly(
            AnomalyCode.SUBTOTAL_MISMATCH,
            "Le total HT ne correspond pas à la somme des lignes.",
            expected=subtotal,
            actual=invoice.subtotal,
        )
    if invoice.vat_total is not None and abs(vat - invoice.vat_total) > tolerance:
        yield _amount_anomaly(
            AnomalyCode.VAT_MISMATCH,
            "Le montant de TVA ne correspond pas aux taux des lignes.",
            expected=vat,
            actual=invoice.vat_total,
        )
    if invoice.total is not None and None not in (invoice.subtotal, invoice.vat_total):
        printed_total = (invoice.subtotal or Decimal(0)) + (invoice.vat_total or Decimal(0))
        if abs(printed_total - invoice.total) > settings.amount_tolerance:
            yield _amount_anomaly(
                AnomalyCode.TOTAL_MISMATCH,
                "Le total TTC ne correspond pas à la somme du HT et de la TVA.",
                expected=printed_total,
                actual=invoice.total,
            )


def check_vat_rates(
    invoice: ExtractedInvoice, _: ControlContext, settings: RuleSettings
) -> Iterator[Anomaly]:
    unusual = {line.vat_rate for line in invoice.lines} - set(settings.allowed_vat_rates)
    for rate in sorted(unusual):
        yield Anomaly(
            code=AnomalyCode.UNUSUAL_VAT_RATE,
            severity=Severity.WARNING,
            message=f"Taux de TVA inhabituel : {format_quantity(rate)} %.",
            actual=f"{format_quantity(rate)} %",
        )


def check_formats(
    invoice: ExtractedInvoice, _: ControlContext, __: RuleSettings
) -> Iterator[Anomaly]:
    if invoice.supplier_ice and not ICE_PATTERN.fullmatch(invoice.supplier_ice):
        yield Anomaly(
            code=AnomalyCode.INVALID_ICE,
            severity=Severity.WARNING,
            message="L'ICE du fournisseur doit contenir 15 chiffres.",
            actual=invoice.supplier_ice,
        )
    if invoice.issue_date and invoice.due_date and invoice.due_date < invoice.issue_date:
        yield Anomaly(
            code=AnomalyCode.INVALID_DATES,
            severity=Severity.WARNING,
            message="La date d'échéance précède la date d'émission.",
            expected=f"après le {invoice.issue_date.isoformat()}",
            actual=invoice.due_date.isoformat(),
        )


def check_suspicious_content(
    invoice: ExtractedInvoice, _: ControlContext, __: RuleSettings
) -> Iterator[Anomaly]:
    texts = [invoice.notes or "", *(line.description for line in invoice.lines)]
    if any(pattern.search(text) for text in texts for pattern in SUSPICIOUS_PATTERNS):
        yield Anomaly(
            code=AnomalyCode.SUSPICIOUS_CONTENT,
            severity=Severity.BLOCKING,
            message="Le document contient un texte qui cherche à influencer le traitement.",
        )


# --- Rapprochement avec les données internes -------------------------------------------------


def check_supplier(
    invoice: ExtractedInvoice, context: ControlContext, _: RuleSettings
) -> Iterator[Anomaly]:
    if context.supplier is None:
        if invoice.supplier_ice:
            yield Anomaly(
                code=AnomalyCode.UNKNOWN_SUPPLIER,
                severity=Severity.BLOCKING,
                message="Aucun fournisseur enregistré ne porte cet ICE.",
                actual=invoice.supplier_ice,
            )
        return
    printed_rib = normalize_identifier(invoice.supplier_rib)
    registered_rib = normalize_identifier(context.supplier.rib)
    if not printed_rib or printed_rib == registered_rib:
        return
    if edit_distance(printed_rib, registered_rib) <= MISREAD_RIB_MAX_EDITS:
        yield Anomaly(
            code=AnomalyCode.BANK_ACCOUNT_UNCLEAR,
            severity=Severity.BLOCKING,
            message=(
                "Le RIB lu est presque identique au RIB enregistré : erreur de lecture probable. "
                "Comparez-le au document, puis corrigez-le."
            ),
            expected=f"{mask_rib(registered_rib)} ({len(registered_rib)} chiffres)",
            actual=f"{mask_rib(printed_rib)} ({len(printed_rib)} chiffres)",
        )
    else:
        yield Anomaly(
            code=AnomalyCode.BANK_ACCOUNT_CHANGED,
            severity=Severity.BLOCKING,
            message="Le RIB imprimé diffère du RIB enregistré : risque de fraude au virement.",
            expected=mask_rib(context.supplier.rib),
            actual=mask_rib(printed_rib),
        )


def check_duplicates(
    invoice: ExtractedInvoice, context: ControlContext, _: RuleSettings
) -> Iterator[Anomaly]:
    number = normalize_identifier(invoice.invoice_number)
    if not number:
        return
    for past in context.past_invoices:
        if normalize_identifier(past.invoice_number) == number:
            yield Anomaly(
                code=AnomalyCode.DUPLICATE_INVOICE,
                severity=Severity.BLOCKING,
                message=f"La facture {past.invoice_number} est déjà enregistrée ({past.status}).",
                actual=invoice.invoice_number,
                impact=invoice.total,
            )
            return
    for past in context.past_invoices:
        if _looks_like_duplicate(invoice, past):
            yield Anomaly(
                code=AnomalyCode.PROBABLE_DUPLICATE,
                severity=Severity.WARNING,
                message=(
                    f"Même commande et même montant que la facture {past.invoice_number} : "
                    "doublon possible sous un autre numéro."
                ),
                expected=past.invoice_number,
                actual=invoice.invoice_number,
                impact=invoice.total,
            )
            return


def check_purchase_order(
    invoice: ExtractedInvoice, context: ControlContext, settings: RuleSettings
) -> Iterator[Anomaly]:
    if not invoice.po_number:
        yield Anomaly(
            code=AnomalyCode.PO_MISSING,
            severity=Severity.WARNING,
            message="La facture ne mentionne aucun bon de commande.",
        )
        return
    order = context.purchase_order
    if order is None:
        yield Anomaly(
            code=AnomalyCode.PO_NOT_FOUND,
            severity=Severity.BLOCKING,
            message="Le bon de commande cité n'existe pas.",
            actual=invoice.po_number,
        )
        return
    if invoice.supplier_ice and order.supplier_ice != invoice.supplier_ice:
        yield Anomaly(
            code=AnomalyCode.PO_SUPPLIER_MISMATCH,
            severity=Severity.BLOCKING,
            message="Le bon de commande cité appartient à un autre fournisseur.",
            expected=order.supplier_ice,
            actual=invoice.supplier_ice,
        )
        return
    yield from _match_lines(invoice, context, settings)


def _match_lines(
    invoice: ExtractedInvoice, context: ControlContext, settings: RuleSettings
) -> Iterator[Anomaly]:
    assert context.purchase_order is not None  # noqa: S101 - garanti par l'appelant
    invoiced: dict[str, Decimal] = defaultdict(Decimal)
    matched: dict[str, OrderLine] = {}

    for line in invoice.lines:
        ordered = find_order_line(line, context.purchase_order.lines)
        if ordered is None:
            yield Anomaly(
                code=AnomalyCode.ITEM_NOT_ORDERED,
                severity=Severity.BLOCKING,
                message=f"Article absent du bon de commande : {line.description}.",
                actual=line.reference,
                impact=line.line_total,
            )
            continue
        invoiced[ordered.sku] += line.quantity
        matched[ordered.sku] = ordered
        price_gap = line.unit_price - ordered.unit_price
        if price_gap > ordered.unit_price * settings.price_tolerance_ratio:
            yield Anomaly(
                code=AnomalyCode.PRICE_MISMATCH,
                severity=Severity.BLOCKING,
                message=f"Prix unitaire supérieur à la commande : {line.description}.",
                expected=format_amount(ordered.unit_price),
                actual=format_amount(line.unit_price),
                impact=round_amount(price_gap * line.quantity),
            )

    for sku, quantity in invoiced.items():
        received = context.received.get(sku, Decimal(0))
        available = max(received - context.already_invoiced.get(sku, Decimal(0)), Decimal(0))
        if quantity > available:
            ordered = matched[sku]
            yield Anomaly(
                code=AnomalyCode.QUANTITY_EXCEEDS_RECEIVED,
                severity=Severity.BLOCKING,
                message=f"Quantité facturée supérieure à la réception : {ordered.description}.",
                expected=format_quantity(available),
                actual=format_quantity(quantity),
                impact=round_amount((quantity - available) * ordered.unit_price),
            )


# --- Fonctions utilitaires -------------------------------------------------------------------


def find_order_line(line: InvoiceLine, order_lines: list[OrderLine]) -> OrderLine | None:
    """Rapproche par référence, puis par libellé si la référence n'est pas imprimée."""
    reference = normalize_identifier(line.reference)
    if reference:
        return next((o for o in order_lines if normalize_identifier(o.sku) == reference), None)
    label = line.description.casefold().strip()
    return next((o for o in order_lines if o.description.casefold().strip() == label), None)


def edit_distance(first: str, second: str) -> int:
    """Nombre minimal de caractères à ajouter, retirer ou remplacer (distance de Levenshtein)."""
    previous = list(range(len(second) + 1))
    for row, left in enumerate(first, start=1):
        current = [row]
        for column, right in enumerate(second, start=1):
            substitution = previous[column - 1] + (left != right)
            current.append(min(previous[column] + 1, current[-1] + 1, substitution))
        previous = current
    return previous[-1]


def mask_rib(rib: str) -> str:
    """Ne laisse voir que les quatre derniers chiffres, y compris dans les journaux."""
    return f"•••• {normalize_identifier(rib)[-4:]}"


def _looks_like_duplicate(invoice: ExtractedInvoice, past: PastInvoice) -> bool:
    if invoice.total is None or not invoice.po_number:
        return False
    if invoice.issue_date is None or past.issue_date is None:
        return False
    return (
        past.total == invoice.total
        and normalize_identifier(past.po_number) == normalize_identifier(invoice.po_number)
        and abs((invoice.issue_date - past.issue_date).days) <= DUPLICATE_WINDOW_DAYS
    )


def _amount_anomaly(
    code: AnomalyCode, message: str, *, expected: Decimal, actual: Decimal
) -> Anomaly:
    return Anomaly(
        code=code,
        severity=Severity.BLOCKING,
        message=message,
        expected=format_amount(expected),
        actual=format_amount(actual),
        impact=round_amount(actual - expected),
    )


ALL_RULES: tuple[Rule, ...] = (
    check_required_fields,
    check_line_totals,
    check_totals,
    check_vat_rates,
    check_formats,
    check_suspicious_content,
    check_supplier,
    check_duplicates,
    check_purchase_order,
)
