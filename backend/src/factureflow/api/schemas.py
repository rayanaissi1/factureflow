"""Contrats de l'API."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from factureflow.domain.models import Anomaly, ExtractedInvoice, Recommendation
from factureflow.domain.status import Decision, InvoiceStatus, Role


class _FromRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginRequest(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=200)


class UserView(_FromRow):
    username: str
    full_name: str
    role: Role


class LoginResponse(BaseModel):
    access_token: str
    user: UserView


class InvoiceSummary(_FromRow):
    id: str
    status: InvoiceStatus
    filename: str
    created_at: datetime
    supplier_name: str | None
    invoice_number: str | None
    issue_date: date | None
    total: Decimal | None
    anomaly_count: int = 0
    recommended_action: str | None = None


class InvoicePage(BaseModel):
    items: list[InvoiceSummary]
    total: int


class AuditEventView(_FromRow):
    at: datetime
    actor: str
    action: str
    details: dict[str, Any]


class LlmCallView(_FromRow):
    step: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    cost_usd: Decimal | None


class InvoiceDetail(InvoiceSummary):
    content_type: str | None
    uploaded_by: str
    processed_at: datetime | None
    error: str | None
    extraction: ExtractedInvoice | None
    extraction_source: str | None
    corrected_fields: list[str]
    anomalies: list[Anomaly]
    recommendation: Recommendation | None
    agent_trace: list[dict[str, Any]]
    decided_by: str | None
    decided_at: datetime | None
    decision_comment: str | None
    history: list[AuditEventView] = []
    llm_calls: list[LlmCallView] = []


class DecisionRequest(BaseModel):
    decision: Decision
    comment: str = Field(default="", max_length=2000)
