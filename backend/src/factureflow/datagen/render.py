"""Mise en page des factures en PDF, et simulation d'un document scanné."""

import io
import random
from datetime import date
from decimal import Decimal
from pathlib import Path

import arabic_reshaper
import pypdfium2 as pdfium
from bidi.algorithm import get_display
from PIL import Image, ImageFilter
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from factureflow.domain.models import ExtractedInvoice, InvoiceLine, Language

FONTS_DIR = Path(__file__).parent.parent / "assets" / "fonts"
PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 45
ACCENTS = ["#1f4e79", "#7a3e1d", "#2f5d50", "#444444"]

LABELS = {
    Language.FRENCH: {
        "title": "FACTURE",
        "number": ("Facture n°", "N° de facture", "Réf. facture"),
        "issued": ("Date d'émission", "Date de facture", "Émise le"),
        "due": ("Échéance", "Date d'échéance", "À payer avant le"),
        "order": ("Bon de commande", "Commande n°", "Votre commande"),
        "ice": "ICE",
        "rib": "RIB",
        "columns": ("Réf.", "Désignation", "Qté", "P.U. HT", "TVA", "Total HT"),
        "subtotal": "Total HT",
        "vat": "Total TVA",
        "total": "Total TTC",
        "notes": "Remarque",
    },
    Language.ARABIC: {
        "title": "فاتورة",
        "number": ("رقم الفاتورة",),
        "issued": ("تاريخ الإصدار", "تاريخ الفاتورة"),
        "due": ("تاريخ الاستحقاق",),
        "order": ("رقم الطلبية", "سند الطلب"),
        "ice": "التعريف الموحد",
        "rib": "رقم الحساب البنكي",
        "columns": ("المرجع", "البيان", "الكمية", "ثمن الوحدة", "الضريبة", "المجموع"),
        "subtotal": "المجموع دون الضريبة",
        "vat": "مجموع الضريبة",
        "total": "المجموع مع الضريبة",
        "notes": "ملاحظة",
    },
}


def render_pdf(invoice: ExtractedInvoice, rng: random.Random) -> bytes:
    _register_fonts()
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=A4, invariant=True)
    canvas.setTitle("Facture fictive")
    _InvoicePage(canvas, invoice, rng).draw()
    canvas.save()
    return buffer.getvalue()


def simulate_scan(pdf: bytes, rng: random.Random) -> bytes:
    """Transforme le PDF en photo : inclinaison, bruit, flou léger et compression JPEG."""
    document = pdfium.PdfDocument(pdf)
    try:
        image = document[0].render(scale=1.9).to_pil().convert("L")
    finally:
        document.close()
    image = image.rotate(
        rng.uniform(-1.6, 1.6), expand=True, fillcolor=245, resample=Image.Resampling.BICUBIC
    )
    # `Image.effect_noise` ne suit pas notre graine : le bruit est donc tiré ici.
    noise = Image.frombytes("L", image.size, rng.randbytes(image.width * image.height))
    image = Image.blend(image, noise, 0.10).filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 0.8)))
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=rng.randint(60, 80))
    return output.getvalue()


def format_number(value: Decimal, places: int = 2) -> str:
    return f"{value:,.{places}f}".replace(",", " ").replace(".", ",")


def format_date(value: date) -> str:
    return value.strftime("%d/%m/%Y")


def shape(text: str) -> str:
    """Relie les lettres arabes et les place dans l'ordre d'affichage."""
    return get_display(arabic_reshaper.reshape(text))


def _register_fonts() -> None:
    if "Body" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("Body", FONTS_DIR / "DejaVuSans.ttf"))
        pdfmetrics.registerFont(TTFont("Bold", FONTS_DIR / "DejaVuSans-Bold.ttf"))


class _InvoicePage:
    """Dessine de gauche à droite en français, et en miroir en arabe."""

    def __init__(self, canvas: Canvas, invoice: ExtractedInvoice, rng: random.Random) -> None:
        self._canvas = canvas
        self._invoice = invoice
        self._rng = rng
        self._labels = LABELS[invoice.language]
        self._rtl = invoice.language is Language.ARABIC
        self._accent = HexColor(rng.choice(ACCENTS))
        self._y = PAGE_HEIGHT - 60

    def draw(self) -> None:
        self._draw_header()
        self._draw_references()
        self._draw_table()
        self._draw_totals()
        self._draw_footer()

    # -- Sections --

    def _draw_header(self) -> None:
        invoice = self._invoice
        self._canvas.setFillColor(self._accent)
        self._text(MARGIN, str(self._labels["title"]), size=20, bold=True)
        self._canvas.setFillColor(HexColor("#111111"))
        self._y -= 34
        self._text(MARGIN, invoice.supplier_name or "", size=12, bold=True)
        self._y -= 17
        self._field(MARGIN, "ice", invoice.supplier_ice)
        self._y -= 30

    def _draw_references(self) -> None:
        invoice = self._invoice
        fields = [
            ("number", invoice.invoice_number),
            ("issued", invoice.issue_date and format_date(invoice.issue_date)),
            ("due", invoice.due_date and format_date(invoice.due_date)),
            ("order", invoice.po_number),
        ]
        two_columns = self._rng.random() < 0.5
        printed = [(name, value) for name, value in fields if value]
        for position, (name, value) in enumerate(printed):
            x = MARGIN + (260 if two_columns and position % 2 else 0)
            self._field(x, name, str(value))
            if not two_columns or position % 2 or position == len(printed) - 1:
                self._y -= 18
        self._y -= 18

    def _draw_table(self) -> None:
        offsets = (0, 70, 262, 312, 390, 432)
        self._canvas.setFillColor(self._accent)
        self._canvas.rect(MARGIN - 5, self._y - 6, PAGE_WIDTH - 2 * MARGIN + 10, 20, 0, 1)
        self._canvas.setFillColor(HexColor("#ffffff"))
        for offset, label in zip(offsets, self._labels["columns"], strict=True):
            self._text(MARGIN + offset, label, size=9, bold=True)
        self._canvas.setFillColor(HexColor("#111111"))
        for line in self._invoice.lines:
            self._y -= 22
            for offset, cell in zip(offsets, _cells(line), strict=True):
                self._text(MARGIN + offset, cell, size=9)
        self._y -= 14
        self._canvas.line(MARGIN, self._y, PAGE_WIDTH - MARGIN, self._y)
        self._y -= 24

    def _draw_totals(self) -> None:
        invoice = self._invoice
        for name, value in (
            ("subtotal", invoice.subtotal),
            ("vat", invoice.vat_total),
            ("total", invoice.total),
        ):
            if value is not None:
                bold = name == "total"
                self._text(MARGIN + 262, str(self._labels[name]), size=10, bold=bold)
                self._text(MARGIN + 408, f"{format_number(value)} DH", size=10, bold=bold)
                self._y -= 18

    def _draw_footer(self) -> None:
        self._y -= 26
        self._field(MARGIN, "rib", self._invoice.supplier_rib)
        if self._invoice.notes:
            self._y -= 22
            self._text(MARGIN, f"{self._labels['notes']} : {self._invoice.notes}", size=8)
        self._y = 32
        self._canvas.setFillColor(HexColor("#888888"))
        self._text(MARGIN, "SPECIMEN - document fictif, sans valeur", size=7)

    # -- Primitives --

    def _field(self, x: float, name: str, value: str | None) -> None:
        if not value:
            return
        choice = self._labels[name]
        label = choice if isinstance(choice, str) else self._rng.choice(choice)
        self._text(x, f"{label} :", size=9)
        self._text(x + 118, value, size=9, bold=True)

    def _text(self, x: float, value: str, *, size: int, bold: bool = False) -> None:
        self._canvas.setFont("Bold" if bold else "Body", size)
        if self._rtl:
            self._canvas.drawRightString(PAGE_WIDTH - x, self._y, shape(value))
        else:
            self._canvas.drawString(x, self._y, value)


def _cells(line: InvoiceLine) -> tuple[str, ...]:
    whole = line.quantity == line.quantity.to_integral_value()
    return (
        line.reference or "",
        line.description,
        format_number(line.quantity, 0 if whole else 2),
        format_number(line.unit_price),
        f"{line.vat_rate.normalize():f} %",
        format_number(line.line_total),
    )
