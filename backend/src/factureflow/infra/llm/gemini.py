"""Connecteur Google Gemini, dont l'API propose un palier gratuit.

Sur ce palier, Google peut utiliser les données envoyées pour améliorer ses produits : à réserver
aux factures fictives.
"""

import time

from google import genai
from google.genai import errors, types
from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_google_genai import ChatGoogleGenerativeAI

from factureflow.application.ports import Document, ExtractionResult, LlmUsage
from factureflow.domain.errors import ExtractionError
from factureflow.infra.llm.pricing import estimate_cost
from factureflow.infra.llm.schema import EXTRACTION_PROMPT, InvoiceDto, to_domain
from factureflow.infra.llm.vision import INSTRUCTION, STEP, elapsed_ms

MAX_ATTEMPTS = 5
_MESSAGES = {
    400: "Demande refusée par Gemini : clé invalide ou document non pris en charge.",
    403: "Clé Gemini refusée.",
    404: "Modèle Gemini introuvable : vérifiez FF_GEMINI_MODEL.",
    429: "Quota Gemini atteint, réessayez plus tard.",
}


def build_client(api_key: str, timeout_seconds: float, base_url: str | None = None) -> genai.Client:
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            base_url=base_url,
            timeout=round(timeout_seconds * 1000),  # En millisecondes.
            retry_options=types.HttpRetryOptions(
                attempts=MAX_ATTEMPTS,
                initial_delay=4,
                max_delay=60,
                http_status_codes=[408, 429, 500, 502, 503, 504],
            ),
        ),
    )


def build_gemini_chat(
    model: str,
    api_key: str,
    timeout_seconds: float,
    limiter: InMemoryRateLimiter | None,
    base_url: str | None = None,
) -> BaseChatModel:
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=api_key,
        timeout=timeout_seconds,
        max_retries=MAX_ATTEMPTS,
        rate_limiter=limiter,
        base_url=base_url,
    )


class GeminiExtractor:
    def __init__(
        self, client: genai.Client, model: str, limiter: InMemoryRateLimiter | None = None
    ) -> None:
        self._client = client
        self._model = model
        self._limiter = limiter

    def extract(self, document: Document) -> ExtractionResult:
        if self._limiter:
            self._limiter.acquire()
        started = time.perf_counter()
        try:
            response = self._client.models.generate_content(
                model=self._model,
                contents=types.Content(
                    role="user",
                    parts=[
                        types.Part.from_bytes(
                            data=document.content, mime_type=document.content_type
                        ),
                        types.Part.from_text(text=INSTRUCTION),
                    ],
                ),
                config=types.GenerateContentConfig(
                    system_instruction=EXTRACTION_PROMPT,
                    response_mime_type="application/json",
                    response_json_schema=InvoiceDto.model_json_schema(),
                ),
            )
            dto = InvoiceDto.model_validate_json(response.text or "")
        except errors.APIError as error:
            message = _MESSAGES.get(error.code, f"Erreur de l'API Gemini ({error.code}).")
            raise ExtractionError(message) from error
        except ValueError as error:  # Réponse vide, coupée ou contraire au schéma.
            raise ExtractionError("Réponse du modèle incomplète ou illisible.") from error

        usage = response.usage_metadata
        input_tokens = (usage.prompt_token_count or 0) if usage else 0
        # Les tokens de réflexion sont comptés à part, mais facturés comme une sortie.
        output_tokens = (
            (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0) if usage else 0
        )
        return ExtractionResult(
            invoice=to_domain(dto),
            source=f"gemini:{self._model}",
            usage=LlmUsage(
                step=STEP,
                model=self._model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_ms=elapsed_ms(started),
                cost_usd=estimate_cost(self._model, input_tokens, output_tokens),
            ),
        )
