"""Connecteur Gemini face à un faux serveur HTTP : les vraies bibliothèques, sans le réseau."""

import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from factureflow.agent.investigator import LangGraphInvestigator, in_memory_tools
from factureflow.application.ports import Document
from factureflow.datagen.scenarios import Scenario
from factureflow.domain.errors import ExtractionError
from factureflow.domain.models import RecommendedAction
from factureflow.domain.rules import run_controls
from factureflow.infra.db.lookup import ReferenceLookup
from factureflow.infra.llm.gemini import GeminiExtractor, build_client, build_gemini_chat
from factureflow.mcp_server import build_server

MODEL = "gemini-3.5-flash-lite"
SIGNATURE = "c2lnbmF0dXJlLWRlLXRlc3Q="


@dataclass
class FakeGemini:
    replies: list[tuple[int, dict[str, Any]]] = field(default_factory=list)
    requests: list[dict[str, Any]] = field(default_factory=list)
    url: str = ""

    def reply(self, *parts: dict[str, Any]) -> None:
        body = {
            "candidates": [
                {"content": {"role": "model", "parts": list(parts)}, "finishReason": "STOP"}
            ],
            "usageMetadata": {
                "promptTokenCount": 800,
                "candidatesTokenCount": 100,
                "thoughtsTokenCount": 50,
                "totalTokenCount": 950,
            },
        }
        self.replies.append((200, body))


@pytest.fixture
def gemini() -> Iterator[FakeGemini]:
    fake = FakeGemini()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers["Content-Length"])
            fake.requests.append(json.loads(self.rfile.read(length)))
            status, body = fake.replies.pop(0)
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    fake.url = f"http://127.0.0.1:{server.server_port}"
    yield fake
    server.shutdown()
    server.server_close()


def extract(gemini: FakeGemini):
    extractor = GeminiExtractor(build_client("test", 10, gemini.url), MODEL)
    return extractor.extract(Document(b"\xff\xd8\xff", "image/jpeg"))


def test_document_is_sent_with_a_schema(gemini, cases):
    truth = cases[Scenario.CLEAN].truth
    gemini.reply({"text": truth.model_dump_json()})
    result = extract(gemini)
    assert result.invoice.total == truth.total
    assert result.usage.output_tokens == 150
    [request] = gemini.requests
    assert request["contents"][0]["parts"][0]["inlineData"]["mime_type"] == "image/jpeg"
    assert "responseJsonSchema" in request["generationConfig"]


@pytest.mark.parametrize(
    ("status", "message"), [(400, "refusée"), (403, "refusée"), (404, "introuvable")]
)
def test_api_errors_are_explained(gemini, status, message):
    gemini.replies.append((status, {"error": {"code": status, "message": "x", "status": "X"}}))
    with pytest.raises(ExtractionError, match=message):
        extract(gemini)


def test_cut_reply_is_reported(gemini):
    gemini.reply({"text": '{"language": "fr", "invoice'})
    with pytest.raises(ExtractionError, match="incomplète"):
        extract(gemini)


def test_agent_uses_mcp_tools_and_returns_thought_signatures(gemini, container, cases):
    invoice = cases[Scenario.PRICE_INCREASE].truth
    with container.sessions() as session:
        anomalies = run_controls(invoice, ReferenceLookup(session).control_context(invoice))
    order = {"name": "get_purchase_order", "args": {"po_number": invoice.po_number}}
    conclusion = {
        "action": "REQUEST_CORRECTION",
        "summary": "Prix supérieur à la commande.",
        "root_cause": "Hausse non convenue.",
        "evidence": [{"source": "get_purchase_order", "finding": "Prix convenu inférieur."}],
        "email_draft": {"subject": "Correction", "body": "Bonjour"},
    }
    gemini.reply({"functionCall": order, "thoughtSignature": SIGNATURE})
    gemini.reply({"functionCall": {"name": "submit_recommendation", "args": conclusion}})
    investigator = LangGraphInvestigator(
        build_gemini_chat(MODEL, "test", 10, None, gemini.url),
        in_memory_tools(build_server(container.sessions)),
        model_name=MODEL,
    )
    result = investigator.investigate(invoice, anomalies)

    assert result.recommendation.action is RecommendedAction.REQUEST_CORRECTION
    assert result.recommendation.evidence
    assert invoice.po_number in result.trace[0]["result"]
    declared = {
        function["name"]
        for tool in gemini.requests[0]["tools"]
        for function in tool["functionDeclarations"]
    }
    assert {"get_purchase_order", "submit_recommendation"} <= declared
    # Sans cette signature, l'API réelle peut refuser la suite de la conversation.
    assert SIGNATURE in json.dumps(gemini.requests[1])
