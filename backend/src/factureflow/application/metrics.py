"""Indicateurs du tableau de bord."""

from collections import Counter
from decimal import Decimal
from statistics import median
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from factureflow.domain.status import Decision, InvoiceStatus
from factureflow.infra.db.tables import InvoiceRow, LlmCallRow

SAMPLE_SIZE = 2000

_DECISION_BY_STATUS = {decision.resulting_status: decision for decision in Decision}


class Metrics(BaseModel):
    by_status: dict[str, int]
    anomalies_by_code: dict[str, int]
    decided: int
    agreement_rate: float | None
    untouched_rate: float | None
    median_processing_seconds: float | None
    llm_cost_usd: Decimal
    llm_calls_without_price: int
    contested_amount: Decimal


def compute_metrics(session: Session) -> Metrics:
    """Calcule sur les `SAMPLE_SIZE` factures les plus récentes, hors historique importé."""
    uploaded = InvoiceRow.storage_key.is_not(None)
    status_counts = select(InvoiceRow.status, func.count()).where(uploaded)
    by_status = {
        InvoiceStatus(status).value: count
        for status, count in session.execute(status_counts.group_by(InvoiceRow.status))
    }
    recent = list(
        session.scalars(
            select(InvoiceRow)
            .where(uploaded)
            .order_by(InvoiceRow.created_at.desc())
            .limit(SAMPLE_SIZE)
        )
    )
    decided = [row for row in recent if row.decided_at]
    durations = [
        (row.processed_at - row.processing_started_at).total_seconds()
        for row in recent
        if row.processed_at and row.processing_started_at
    ]
    contested = [row for row in decided if row.status != InvoiceStatus.APPROVED]
    cost, unpriced = session.execute(
        select(func.sum(LlmCallRow.cost_usd), func.count().filter(LlmCallRow.cost_usd.is_(None)))
    ).one()
    return Metrics(
        by_status=by_status,
        anomalies_by_code=dict(
            Counter(item["code"] for row in recent for item in row.anomalies).most_common()
        ),
        decided=len(decided),
        agreement_rate=_share(decided, _follows_recommendation),
        untouched_rate=_share(decided, lambda row: not row.corrected_fields),
        median_processing_seconds=median(durations) if durations else None,
        llm_cost_usd=Decimal(cost or 0),
        llm_calls_without_price=unpriced,
        contested_amount=sum((_impact(row.anomalies) for row in contested), Decimal(0)),
    )


def _follows_recommendation(row: InvoiceRow) -> bool:
    recommended = (row.recommendation or {}).get("action")
    return recommended == _DECISION_BY_STATUS[InvoiceStatus(row.status)]


def _share(rows: list[InvoiceRow], condition: Any) -> float | None:
    return sum(map(condition, rows)) / len(rows) if rows else None


def _impact(anomalies: list[dict[str, Any]]) -> Decimal:
    """Retient l'écart le plus élevé : additionner des anomalies liées compterait double."""
    impacts = [Decimal(item["impact"]) for item in anomalies if item.get("impact")]
    return max([*impacts, Decimal(0)])
