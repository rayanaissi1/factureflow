from decimal import Decimal

import pytest

from factureflow.domain.errors import ConflictError, ForbiddenError, InvalidInputError
from factureflow.domain.models import (
    Anomaly,
    AnomalyCode,
    EmailDraft,
    Evidence,
    Recommendation,
    RecommendedAction,
    Severity,
)
from factureflow.domain.policy import apply_guardrails, ensure_decision_allowed
from factureflow.domain.status import Decision, InvoiceStatus, Role, ensure_transition


def anomaly(code: AnomalyCode, severity: Severity = Severity.BLOCKING) -> Anomaly:
    return Anomaly(code=code, severity=severity, message="test")


def recommendation(action: RecommendedAction, **changes) -> Recommendation:
    return Recommendation(action=action, summary="s", root_cause="c", **changes)


PRICE = anomaly(AnomalyCode.PRICE_MISMATCH)
FRAUD = anomaly(AnomalyCode.BANK_ACCOUNT_CHANGED)
WARNING = anomaly(AnomalyCode.PO_MISSING, Severity.WARNING)
EMAIL = EmailDraft(subject="Correction", body="Bonjour")


def test_agent_cannot_approve_a_blocking_anomaly():
    result = apply_guardrails(recommendation(RecommendedAction.APPROVE), [PRICE], set())
    assert result.action is RecommendedAction.ESCALATE
    assert result.overridden_action is RecommendedAction.APPROVE
    assert result.guardrail_notes


def test_agent_may_approve_a_warning():
    result = apply_guardrails(recommendation(RecommendedAction.APPROVE), [WARNING], set())
    assert result.action is RecommendedAction.APPROVE
    assert result.overridden_action is None


def test_suspected_fraud_never_sends_an_email():
    draft = recommendation(RecommendedAction.REQUEST_CORRECTION, email_draft=EMAIL)
    result = apply_guardrails(draft, [FRAUD], set())
    assert result.action is RecommendedAction.ESCALATE
    assert result.email_draft is None


def test_email_with_a_link_is_removed():
    email = EmailDraft(subject="Correction", body="Voir https://exemple.example")
    draft = recommendation(RecommendedAction.REQUEST_CORRECTION, email_draft=email)
    assert apply_guardrails(draft, [PRICE], set()).email_draft is None


def test_evidence_from_an_unused_tool_is_removed():
    draft = recommendation(
        RecommendedAction.REJECT,
        evidence=[
            Evidence(source="search_invoices", finding="inventé"),
            Evidence(source="get_purchase_order", finding="lu"),
            Evidence(source="facture", finding="lu"),
        ],
    )
    result = apply_guardrails(draft, [PRICE], {"get_purchase_order"})
    assert [item.source for item in result.evidence] == ["get_purchase_order", "facture"]


def decide(decision=Decision.APPROVE, **changes) -> None:
    values = {
        "role": Role.ACCOUNTANT,
        "total": Decimal(1000),
        "anomalies": [],
        "comment": "",
        "manager_threshold": Decimal(50000),
    }
    ensure_decision_allowed(decision, **(values | changes))


def test_accountant_approves_a_clean_invoice():
    decide()


@pytest.mark.parametrize(
    "changes",
    [
        {"total": Decimal(50000)},
        {"anomalies": [PRICE], "comment": "justification complète"},
        {
            "role": Role.MANAGER,
            "anomalies": [anomaly(AnomalyCode.DUPLICATE_INVOICE)],
            "comment": "justification complète",
        },
    ],
)
def test_forbidden_approvals(changes):
    with pytest.raises(ForbiddenError):
        decide(**changes)


def test_manager_must_justify_an_override():
    with pytest.raises(InvalidInputError):
        decide(role=Role.MANAGER, anomalies=[PRICE], comment="ok")
    decide(role=Role.MANAGER, anomalies=[PRICE], comment="Hausse acceptée par contrat")


def test_rejection_requires_a_comment():
    with pytest.raises(InvalidInputError):
        decide(Decision.REJECT)


def test_a_decision_is_final():
    with pytest.raises(ConflictError):
        ensure_transition(InvoiceStatus.APPROVED, InvoiceStatus.REJECTED)
