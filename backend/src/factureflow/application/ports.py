"""Interfaces attendues par les cas d'usage. L'infrastructure fournit les implémentations."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from factureflow.domain.models import Anomaly, ExtractedInvoice, Recommendation


@dataclass(frozen=True)
class Document:
    content: bytes
    content_type: str

    @property
    def is_pdf(self) -> bool:
        return self.content_type == "application/pdf"


@dataclass(frozen=True)
class LlmUsage:
    step: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    cost_usd: Decimal | None = None


@dataclass(frozen=True)
class ExtractionResult:
    invoice: ExtractedInvoice
    source: str
    usage: LlmUsage | None = None


@dataclass(frozen=True)
class Investigation:
    recommendation: Recommendation
    trace: list[dict[str, Any]] = field(default_factory=list)
    usages: list[LlmUsage] = field(default_factory=list)


class InvoiceExtractor(Protocol):
    def extract(self, document: Document) -> ExtractionResult:
        """Lit une facture. Lève `ExtractionError` si le document est inexploitable."""
        ...


class Investigator(Protocol):
    def investigate(self, invoice: ExtractedInvoice, anomalies: list[Anomaly]) -> Investigation: ...


class DocumentStorage(Protocol):
    def save(self, content: bytes, extension: str) -> str: ...

    def load(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...


class ProcessingQueue(Protocol):
    def enqueue(self, invoice_id: str) -> None: ...
