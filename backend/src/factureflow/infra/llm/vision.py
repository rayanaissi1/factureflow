"""Extraction par modèle de vision : Claude ou un modèle servi par Ollama."""

import base64
import io
import time
from typing import Any

import anthropic
import ollama
import pypdfium2 as pdfium
from pydantic import ValidationError

from factureflow.application.ports import Document, ExtractionResult, LlmUsage
from factureflow.domain.errors import ExtractionError
from factureflow.infra.llm.pricing import estimate_cost
from factureflow.infra.llm.schema import EXTRACTION_PROMPT, InvoiceDto, to_domain

MAX_PAGES = 5
RENDER_SCALE = 2.0
STEP = "extraction"
INSTRUCTION = "Recopie le contenu de cette facture."


class AnthropicExtractor:
    """Envoie le document d'origine à Claude, avec une sortie structurée garantie par schéma."""

    def __init__(self, client: anthropic.Anthropic, model: str) -> None:
        self._client = client
        self._model = model

    def extract(self, document: Document) -> ExtractionResult:
        started = time.perf_counter()
        try:
            response = self._client.beta.messages.parse(
                model=self._model,
                max_tokens=16_000,
                system=EXTRACTION_PROMPT,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            _document_block(document),
                            {"type": "text", "text": INSTRUCTION},
                        ],
                    }
                ],
                output_format=InvoiceDto,
                output_config={"effort": "medium"},
                # En cas de refus à tort, l'API relance la demande sur un autre modèle Claude.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except ValueError as error:  # JSON coupé ou contraire au schéma.
            raise ExtractionError("Réponse du modèle incomplète ou illisible.") from error
        except anthropic.AuthenticationError as error:
            raise ExtractionError("Clé d'API Anthropic absente ou invalide.") from error
        except anthropic.RateLimitError as error:
            raise ExtractionError("Quota Anthropic atteint, réessayez plus tard.") from error
        except anthropic.APIStatusError as error:
            raise ExtractionError(f"Erreur de l'API Anthropic ({error.status_code}).") from error
        except anthropic.APIConnectionError as error:
            raise ExtractionError("API Anthropic injoignable.") from error

        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise ExtractionError(f"Réponse du modèle inexploitable ({response.stop_reason}).")

        usage = response.usage
        input_tokens = (
            usage.input_tokens
            + (usage.cache_read_input_tokens or 0)
            + (usage.cache_creation_input_tokens or 0)
        )
        return ExtractionResult(
            invoice=to_domain(response.parsed_output),
            source=f"anthropic:{response.model}",
            usage=LlmUsage(
                step=STEP,
                model=response.model,
                input_tokens=input_tokens,
                output_tokens=usage.output_tokens,
                latency_ms=elapsed_ms(started),
                cost_usd=estimate_cost(response.model, input_tokens, usage.output_tokens),
            ),
        )


class OllamaExtractor:
    """Modèle local ou Ollama Cloud. Les PDF sont convertis en images avant l'envoi."""

    def __init__(self, client: ollama.Client, model: str) -> None:
        self._client = client
        self._model = model

    def extract(self, document: Document) -> ExtractionResult:
        images = render_pages(document) if document.is_pdf else [document.content]
        started = time.perf_counter()
        try:
            response = self._client.chat(
                model=self._model,
                messages=[
                    {"role": "system", "content": EXTRACTION_PROMPT},
                    {"role": "user", "content": INSTRUCTION, "images": images},
                ],
                format=InvoiceDto.model_json_schema(),
                options={"temperature": 0},
            )
            dto = InvoiceDto.model_validate_json(response.message.content or "")
        except ollama.ResponseError as error:
            raise ExtractionError(f"Erreur d'Ollama : {error.error}") from error
        except ConnectionError as error:
            raise ExtractionError("Ollama est injoignable.") from error
        except ValidationError as error:
            raise ExtractionError("Réponse du modèle incomplète ou illisible.") from error

        return ExtractionResult(
            invoice=to_domain(dto),
            source=f"ollama:{self._model}",
            usage=LlmUsage(
                step=STEP,
                model=self._model,
                input_tokens=response.prompt_eval_count or 0,
                output_tokens=response.eval_count or 0,
                latency_ms=elapsed_ms(started),
            ),
        )


def render_pages(document: Document) -> list[bytes]:
    """Convertit un PDF en images PNG. Refuse un document trop long plutôt que de le tronquer."""
    try:
        pdf = pdfium.PdfDocument(document.content)
    except pdfium.PdfiumError as error:
        raise ExtractionError("Fichier PDF illisible.") from error
    try:
        if len(pdf) > MAX_PAGES:
            raise ExtractionError(f"Document trop long : {MAX_PAGES} pages au maximum.")
        pages = []
        for page in pdf:
            buffer = io.BytesIO()
            page.render(scale=RENDER_SCALE).to_pil().save(buffer, format="PNG")
            pages.append(buffer.getvalue())
        return pages
    finally:
        pdf.close()


def _document_block(document: Document) -> Any:
    return {
        "type": "document" if document.is_pdf else "image",
        "source": {
            "type": "base64",
            "media_type": document.content_type,
            "data": base64.standard_b64encode(document.content).decode("ascii"),
        },
    }


def elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)
