"""Choix du fournisseur de modèles, d'après la configuration."""

from functools import lru_cache
from typing import Any

import anthropic
import ollama
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_ollama import ChatOllama

from factureflow.agent.offline_model import OfflineInvestigatorModel
from factureflow.application.ports import InvoiceExtractor
from factureflow.config import LlmProvider, Settings
from factureflow.infra.llm.pdf_text import PdfTextExtractor
from factureflow.infra.llm.vision import AnthropicExtractor, OllamaExtractor


@lru_cache
def _rate_limiter(requests_per_minute: int) -> InMemoryRateLimiter:
    """Partagé entre la lecture et l'agent : le quota du fournisseur porte sur leur total."""
    return InMemoryRateLimiter(requests_per_second=requests_per_minute / 60, max_bucket_size=1)


def _limiter_for(settings: Settings) -> InMemoryRateLimiter | None:
    limit = settings.llm_requests_per_minute
    return _rate_limiter(limit) if limit else None


def build_extractor(settings: Settings) -> InvoiceExtractor:
    match settings.llm_provider:
        case LlmProvider.ANTHROPIC:
            key = settings.anthropic_api_key
            client = anthropic.Anthropic(
                api_key=key.get_secret_value() if key else None,
                timeout=settings.llm_timeout_seconds,
            )
            return AnthropicExtractor(client, settings.anthropic_model)
        case LlmProvider.GEMINI:
            # Import différé : les bibliothèques Google sont lourdes, on ne les charge qu'au besoin.
            from factureflow.infra.llm.gemini import GeminiExtractor, build_client

            return GeminiExtractor(
                build_client(_gemini_key(settings), settings.llm_timeout_seconds),
                settings.gemini_model,
                _limiter_for(settings),
            )
        case LlmProvider.OLLAMA:
            return OllamaExtractor(
                ollama.Client(
                    host=settings.ollama_base_url,
                    timeout=settings.llm_timeout_seconds,
                    headers=_ollama_headers(settings),
                ),
                settings.ollama_vision_model,
            )
        case LlmProvider.OFFLINE:
            return PdfTextExtractor()


def build_chat_model(settings: Settings) -> tuple[BaseChatModel, str]:
    """Renvoie le modèle de l'agent et le nom sous lequel ses coûts sont suivis."""
    match settings.llm_provider:
        case LlmProvider.ANTHROPIC:
            options: dict[str, Any] = {}
            if settings.anthropic_api_key:
                options["anthropic_api_key"] = settings.anthropic_api_key
            return (
                ChatAnthropic(
                    model=settings.anthropic_model,
                    max_tokens=16_000,
                    thinking={"type": "adaptive"},
                    output_config={"effort": "medium"},
                    # Chaque étape renvoie tout l'échange : le cache évite de le payer plein tarif.
                    model_kwargs={"cache_control": {"type": "ephemeral"}},
                    default_request_timeout=settings.llm_timeout_seconds,
                    **options,
                ),
                settings.anthropic_model,
            )
        case LlmProvider.GEMINI:
            from factureflow.infra.llm.gemini import build_gemini_chat

            return (
                build_gemini_chat(
                    settings.gemini_model,
                    _gemini_key(settings),
                    settings.llm_timeout_seconds,
                    _limiter_for(settings),
                ),
                settings.gemini_model,
            )
        case LlmProvider.OLLAMA:
            return (
                ChatOllama(
                    model=settings.ollama_agent_model,
                    base_url=settings.ollama_base_url,
                    temperature=0,
                    num_ctx=16_384,
                    client_kwargs={
                        "timeout": settings.llm_timeout_seconds,
                        "headers": _ollama_headers(settings),
                    },
                ),
                settings.ollama_agent_model,
            )
        case LlmProvider.OFFLINE:
            return OfflineInvestigatorModel(), "offline-investigator"


def _gemini_key(settings: Settings) -> str:
    if settings.gemini_api_key is None:
        raise ValueError("GEMINI_API_KEY est vide : créez une clé sur https://aistudio.google.com.")
    return settings.gemini_api_key.get_secret_value()


def _ollama_headers(settings: Settings) -> dict[str, str]:
    """Nécessaire seulement pour appeler https://ollama.com sans passer par Ollama en local."""
    if settings.ollama_api_key is None:
        return {}
    return {"Authorization": f"Bearer {settings.ollama_api_key.get_secret_value()}"}
