"""Configuration de l'application, lue dans l'environnement ou le fichier `.env`."""

from decimal import Decimal
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-secret-change-me-in-production"  # noqa: S105


class LlmProvider(StrEnum):
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OLLAMA = "ollama"
    OFFLINE = "offline"  # Déterministe, sans clé : tests, CI et démonstration locale.


class QueueBackend(StrEnum):
    INLINE = "inline"
    CELERY = "celery"


class McpTransport(StrEnum):
    MEMORY = "memory"
    HTTP = "http"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="FF_",
        env_ignore_empty=True,  # `FF_JWT_SECRET=` laissé vide garde la valeur par défaut.
        extra="ignore",
        populate_by_name=True,
    )

    environment: str = "development"
    log_level: str = "INFO"

    # Persistance
    database_url: str = "sqlite:///./var/factureflow.db"
    mcp_database_url: str | None = None  # Compte en lecture seule, si disponible.
    storage_dir: Path = Path("./var/documents")

    # Traitement asynchrone
    queue_backend: QueueBackend = QueueBackend.INLINE
    redis_url: str = "redis://localhost:6379/0"
    stale_processing_minutes: int = 15

    # Modèles de langage
    llm_provider: LlmProvider = LlmProvider.OFFLINE
    anthropic_model: str = "claude-opus-5-6"
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    ollama_api_key: SecretStr | None = Field(default=None, validation_alias="OLLAMA_API_KEY")
    ollama_base_url: str = "http://localhost:11434"
    ollama_vision_model: str = "gemma4:31b-cloud"
    ollama_agent_model: str = "gemma4:31b-cloud"
    llm_timeout_seconds: float = 180
    # Étale les appels pour respecter un quota gratuit. Vide : aucune limite de notre côté.
    llm_requests_per_minute: int | None = Field(default=None, ge=1)
    agent_max_steps: int = Field(default=8, ge=1)

    # Outils métier exposés par MCP
    mcp_transport: McpTransport = McpTransport.MEMORY
    mcp_url: str = "http://localhost:8001/mcp"

    # Règles métier
    amount_tolerance: Decimal = Decimal("0.05")
    price_tolerance_ratio: Decimal = Decimal("0.01")
    manager_approval_threshold: Decimal = Decimal("50000")
    # À faire valider par un comptable : les taux de TVA évoluent avec les lois de finances.
    allowed_vat_rates: tuple[Decimal, ...] = tuple(map(Decimal, ("0", "7", "10", "14", "20")))

    # API
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    jwt_ttl_minutes: int = 480
    max_upload_bytes: int = 10 * 1024 * 1024
    cors_origins: list[str] = ["http://localhost:5173"]

    # Observabilité (facultatif)
    langfuse_enabled: bool = False

    @model_validator(mode="after")
    def _check_jwt_secret(self) -> "Settings":
        secret = self.jwt_secret.get_secret_value()
        if len(secret) < 32:
            raise ValueError("FF_JWT_SECRET doit contenir au moins 32 caractères.")
        if self.environment == "production" and secret == DEV_JWT_SECRET:
            raise ValueError("FF_JWT_SECRET doit être défini en production.")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
