import json
import random

import anthropic
import httpx
import httpx2
import ollama
import pytest

from factureflow.application.ports import Document
from factureflow.datagen.render import render_pdf, simulate_scan
from factureflow.datagen.scenarios import Scenario, build_cases
from factureflow.domain.errors import ExtractionError
from factureflow.infra.llm.pdf_text import PdfTextExtractor
from factureflow.infra.llm.schema import InvoiceDto, to_domain
from factureflow.infra.llm.vision import AnthropicExtractor, OllamaExtractor, render_pages

PDF = "application/pdf"

DTO = {
    "language": "fr",
    "invoice_number": "FA-1",
    "supplier_name": "Démo",
    "supplier_ice": "0009 0000 1000 001",
    "supplier_rib": None,
    "issue_date": "2026-03-01",
    "due_date": "31/03/2026",
    "po_number": "",
    "currency": None,
    "lines": [
        {
            "reference": "ART-1",
            "description": "Chaise",
            "quantity": 3,
            "unit_price": 19.99,
            "vat_rate": 20,
            "line_total": 59.97,
        }
    ],
    "subtotal": 59.97,
    "vat_total": 11.99,
    "total": 71.96,
    "notes": None,
}


@pytest.mark.parametrize("scenario", [Scenario.CLEAN, Scenario.PROMPT_INJECTION])
def test_digital_pdf_is_read_exactly(cases, scenario):
    truth = cases[scenario].truth
    pdf = render_pdf(truth, random.Random(1))
    assert PdfTextExtractor().extract(Document(pdf, PDF)).invoice == truth


def test_arabic_pdf_identifiers_and_amounts_are_exact():
    truth = next(c.truth for c in build_cases(60) if c.truth.language == "ar")
    pdf = render_pdf(truth, random.Random(1))
    read = PdfTextExtractor().extract(Document(pdf, PDF)).invoice
    for name in ("invoice_number", "po_number", "supplier_ice", "supplier_rib", "total"):
        assert getattr(read, name) == getattr(truth, name)


def test_scan_is_refused_offline(cases):
    scan = simulate_scan(
        render_pdf(cases[Scenario.CLEAN].truth, random.Random(1)), random.Random(1)
    )
    with pytest.raises(ExtractionError):
        PdfTextExtractor().extract(Document(scan, "image/jpeg"))


@pytest.mark.parametrize("read", [PdfTextExtractor().extract, render_pages])
def test_corrupted_pdf_is_reported(read):
    with pytest.raises(ExtractionError):
        read(Document(b"%PDF-1.7 contenu invalide", PDF))


def test_model_output_is_normalised():
    invoice = to_domain(InvoiceDto.model_validate(DTO))
    assert invoice.supplier_ice == "000900001000001"
    assert invoice.po_number is None
    assert invoice.due_date is None  # Format inattendu : on préfère « inconnu » à une devinette.
    assert str(invoice.lines[0].unit_price) == "19.99"


def test_impossible_model_values_are_refused():
    with pytest.raises(ExtractionError):
        to_domain(InvoiceDto.model_validate(DTO | {"total": -5}))


def anthropic_extractor(reply: dict, status: int = 200) -> tuple[AnthropicExtractor, list[dict]]:
    """Vrai client Anthropic, faux réseau : la requête construite par le SDK est vérifiable."""
    requests: list[dict] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(json.loads(request.content))
        return httpx2.Response(status, json=reply)

    client = anthropic.Anthropic(
        api_key="test",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handle)),
    )
    return AnthropicExtractor(client, "claude-opus-5-6"), requests


def message(text: str, stop_reason: str = "end_turn") -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-6",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 200},
    }


def test_anthropic_request_and_cost():
    extractor, requests = anthropic_extractor(message(json.dumps(DTO)))
    result = extractor.extract(Document(b"%PDF-", PDF))
    assert result.invoice.invoice_number == "FA-1"
    assert str(result.usage.cost_usd) == "0.008"
    [request] = requests
    assert request["messages"][0]["content"][0]["type"] == "document"
    assert request["output_config"]["effort"] == "medium"
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert not {"temperature", "tool_choice"} & set(request)


@pytest.mark.parametrize(
    ("reply", "status"),
    [
        (message("{}", "refusal"), 200),
        (message('{"language": "fr", "invoice', "max_tokens"), 200),
        ({"type": "error", "error": {"type": "overloaded_error", "message": "x"}}, 529),
    ],
)
def test_anthropic_failures_become_extraction_errors(reply, status):
    extractor, _ = anthropic_extractor(reply, status)
    with pytest.raises(ExtractionError):
        extractor.extract(Document(b"%PDF-", PDF))


def ollama_extractor(content: str, status: int = 200) -> tuple[OllamaExtractor, list[dict]]:
    requests: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        body = {
            "model": "vision",
            "message": {"role": "assistant", "content": content},
            "done": True,
            "prompt_eval_count": 900,
            "eval_count": 150,
        }
        return httpx.Response(status, json=body if status == 200 else {"error": content})

    client = ollama.Client(host="http://test", transport=httpx.MockTransport(handle))
    return OllamaExtractor(client, "vision"), requests


def test_ollama_receives_page_images_and_a_schema(cases):
    extractor, requests = ollama_extractor(json.dumps(DTO))
    pdf = render_pdf(cases[Scenario.CLEAN].truth, random.Random(1))
    result = extractor.extract(Document(pdf, PDF))
    assert result.usage.input_tokens == 900
    assert result.usage.cost_usd is None  # Tarif inconnu, et non pas gratuit.
    assert len(requests[0]["messages"][1]["images"]) == 1
    assert "invoice_number" in requests[0]["format"]["properties"]


@pytest.mark.parametrize(("content", "status"), [("pas du JSON", 200), ("unauthorized", 401)])
def test_ollama_failures_become_extraction_errors(content, status):
    extractor, _ = ollama_extractor(content, status)
    with pytest.raises(ExtractionError):
        extractor.extract(Document(b"\xff\xd8\xff", "image/jpeg"))
