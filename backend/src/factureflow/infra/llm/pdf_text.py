"""Extraction sans IA, à partir du texte contenu dans un PDF numérique.

Sert de point de comparaison et de mode hors ligne. Elle ne connaît que les libellés du jeu de
données et ne sait pas lire un scan : c'est justement ce que le modèle de vision apporte.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from typing import Any

import pypdfium2 as pdfium

from factureflow.application.ports import Document, ExtractionResult
from factureflow.domain.errors import ExtractionError
from factureflow.domain.models import ExtractedInvoice, InvoiceLine, Language

ARABIC = re.compile(r"[\u0600-\u06FF]")
SKU = re.compile(r"[A-Z]{2,5}-\d{3,}")
ROW_HEIGHT = 5
TABLE_COLUMNS = 6

FIELD_LABELS = {
    "supplier_ice": ("ICE", "التعريف الموحد"),
    "invoice_number": ("Facture n°", "N° de facture", "Réf. facture", "رقم الفاتورة"),
    "issue_date": (
        "Date d'émission", "Date de facture", "Émise le", "تاريخ الإصدار", "تاريخ الفاتورة",
    ),
    "due_date": ("Échéance", "Date d'échéance", "À payer avant le", "تاريخ الاستحقاق"),
    "po_number": (
        "Bon de commande", "Commande n°", "Votre commande", "رقم الطلبية", "سند الطلب",
    ),
    "supplier_rib": ("RIB", "رقم الحساب البنكي"),
    "subtotal": ("Total HT", "المجموع دون الضريبة"),
    "vat_total": ("Total TVA", "مجموع الضريبة"),
    "total": ("Total TTC", "المجموع مع الضريبة"),
}  # fmt: skip
NOTE_LABELS = ("Remarque", "ملاحظة")


@dataclass(frozen=True)
class _Cell:
    left: float
    baseline: float
    text: str


class PdfTextExtractor:
    SOURCE = "offline:pdf-text"

    def extract(self, document: Document) -> ExtractionResult:
        if not document.is_pdf:
            raise ExtractionError(
                "Le mode hors ligne ne lit pas les images. Saisissez les données à la main ou "
                "configurez un modèle de vision."
            )
        cells = _read_cells(document.content)
        if not cells:
            raise ExtractionError("Ce PDF ne contient pas de texte : il s'agit d'un scan.")
        return ExtractionResult(invoice=_parse(cells), source=self.SOURCE)


def _parse(cells: list[_Cell]) -> ExtractedInvoice:
    is_arabic = any(ARABIC.search(cell.text) for cell in cells)
    rows = _group_rows(cells, right_to_left=is_arabic)
    fields: dict[str, str] = {}
    lines: list[InvoiceLine] = []
    notes = None
    label_index = {
        _label_key(label): name for name, labels in FIELD_LABELS.items() for label in labels
    }
    for row in rows:
        if len(row) == TABLE_COLUMNS and SKU.fullmatch(row[0]):
            lines.append(_parse_line(row))
            continue
        for label, value in pairwise(row):
            if name := label_index.get(_label_key(label)):
                fields.setdefault(name, value)
        head, separator, tail = row[0].partition(":")
        if separator and _label_key(head) in map(_label_key, NOTE_LABELS):
            notes = tail.strip()

    return ExtractedInvoice(
        language=Language.ARABIC if is_arabic else Language.FRENCH,
        supplier_name=rows[1][0] if len(rows) > 1 else None,
        invoice_number=fields.get("invoice_number"),
        supplier_ice=fields.get("supplier_ice"),
        supplier_rib=fields.get("supplier_rib"),
        po_number=fields.get("po_number"),
        issue_date=_parse_date(fields.get("issue_date")),
        due_date=_parse_date(fields.get("due_date")),
        lines=lines,
        subtotal=_parse_amount(fields.get("subtotal")),
        vat_total=_parse_amount(fields.get("vat_total")),
        total=_parse_amount(fields.get("total")),
        notes=notes,
    )


def _read_cells(content: bytes) -> list[_Cell]:
    try:
        pdf = pdfium.PdfDocument(content)
    except pdfium.PdfiumError as error:
        raise ExtractionError("Fichier PDF illisible.") from error
    try:
        if len(pdf) == 0:
            return []
        page = pdf[0]
        text_page = page.get_textpage()
        characters = _read_characters(text_page)
        cells = []
        for item in page.get_objects(textpage=text_page):
            if not isinstance(item, pdfium.PdfTextObj):
                continue
            left, bottom, right, top = item.get_bounds()
            text = item.extract().strip()
            if text and not ARABIC.search(text):
                # Dans une page arabe, l'ordre des codes latins est perturbé : on relit à l'œil.
                text = _read_left_to_right(characters, (left, bottom, right, top)) or text
            if text:
                cells.append(_Cell(left, bottom, unicodedata.normalize("NFC", text)))
        return cells
    finally:
        pdf.close()


def _read_characters(text_page: Any) -> list[tuple[float, float, str]]:
    characters = []
    for index in range(text_page.count_chars()):
        left, bottom, right, top = text_page.get_charbox(index, loose=True)
        characters.append(
            ((left + right) / 2, (bottom + top) / 2, text_page.get_text_range(index, 1))
        )
    return characters


def _read_left_to_right(
    characters: list[tuple[float, float, str]], bounds: tuple[float, float, float, float]
) -> str:
    left, bottom, right, top = bounds
    inside = [
        (x, text)
        for x, y, text in characters
        if left - 1 <= x <= right + 1 and bottom - 2 <= y <= top + 2 and text not in "\r\n"
    ]
    return "".join(text for _, text in sorted(inside)).strip()


def _group_rows(cells: list[_Cell], *, right_to_left: bool) -> list[list[str]]:
    ordered = sorted(cells, key=lambda cell: -cell.baseline)
    rows: list[list[_Cell]] = []
    for cell in ordered:
        if rows and abs(rows[-1][0].baseline - cell.baseline) <= ROW_HEIGHT:
            rows[-1].append(cell)
        else:
            rows.append([cell])
    return [
        [cell.text for cell in sorted(row, key=lambda c: c.left, reverse=right_to_left)]
        for row in rows
    ]


def _parse_line(row: list[str]) -> InvoiceLine:
    reference, description, quantity, unit_price, vat_rate, total = row
    return InvoiceLine(
        reference=reference,
        description=description,
        quantity=_parse_amount(quantity) or Decimal(0),
        unit_price=_parse_amount(unit_price) or Decimal(0),
        vat_rate=_parse_amount(vat_rate) or Decimal(0),
        line_total=_parse_amount(total) or Decimal(0),
    )


def _label_key(label: str) -> str:
    return re.sub(r"[\s:]+", " ", label).strip().casefold()


def _parse_amount(text: str | None) -> Decimal | None:
    cleaned = re.sub(r"[^\d,]", "", text or "").replace(",", ".")
    try:
        return Decimal(cleaned) if cleaned else None
    except InvalidOperation:
        return None


def _parse_date(text: str | None) -> date | None:
    try:
        return datetime.strptime(text, "%d/%m/%Y").date() if text else None
    except ValueError:
        return None
