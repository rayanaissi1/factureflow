"""Garde-fous : ce que ni l'agent ni un utilisateur ne peuvent faire, quoi qu'ils proposent."""

import re
from collections.abc import Iterable
from decimal import Decimal

from factureflow.domain.errors import ForbiddenError, InvalidInputError
from factureflow.domain.models import (
    Anomaly,
    AnomalyCode,
    Recommendation,
    RecommendationOrigin,
    RecommendedAction,
    Severity,
)
from factureflow.domain.status import Decision, Role

INVOICE_SOURCE = "facture"
MIN_JUSTIFICATION_LENGTH = 10
_LINK = re.compile(r"https?://|www\.", re.IGNORECASE)
# Répondre par e-mail reviendrait peut-être à écrire au fraudeur : un humain doit appeler.
_FRAUD_CODES = {AnomalyCode.BANK_ACCOUNT_CHANGED, AnomalyCode.SUSPICIOUS_CONTENT}


def has_blocking(anomalies: Iterable[Anomaly]) -> bool:
    return any(anomaly.severity is Severity.BLOCKING for anomaly in anomalies)


def apply_guardrails(
    recommendation: Recommendation, anomalies: list[Anomaly], consulted_tools: set[str]
) -> Recommendation:
    """Corrige une recommandation d'agent et consigne chaque intervention."""
    action = recommendation.action
    email = recommendation.email_draft
    notes = list(recommendation.guardrail_notes)

    if action is RecommendedAction.APPROVE and has_blocking(anomalies):
        action = RecommendedAction.ESCALATE
        notes.append("Approbation refusée : une anomalie bloquante est présente.")

    if {anomaly.code for anomaly in anomalies} & _FRAUD_CODES:
        if action not in (RecommendedAction.ESCALATE, RecommendedAction.REJECT):
            action = RecommendedAction.ESCALATE
            notes.append("Suspicion de fraude : le dossier est transmis à un responsable.")
        if email is not None:
            email = None
            notes.append("E-mail retiré : contacter le fournisseur par un canal déjà connu.")

    if email is not None and action is RecommendedAction.APPROVE:
        email = None
    if email is not None and _LINK.search(email.subject + email.body):
        email = None
        notes.append("E-mail retiré : il contenait un lien.")

    allowed_sources = consulted_tools | {INVOICE_SOURCE}
    evidence = [item for item in recommendation.evidence if item.source in allowed_sources]
    if len(evidence) < len(recommendation.evidence):
        notes.append("Preuve retirée : elle cite une source que l'agent n'a pas consultée.")

    return recommendation.model_copy(
        update={
            "action": action,
            "email_draft": email,
            "evidence": evidence,
            "guardrail_notes": notes,
            "overridden_action": recommendation.action
            if action is not recommendation.action
            else None,
        }
    )


def clean_invoice_recommendation() -> Recommendation:
    return Recommendation(
        action=RecommendedAction.APPROVE,
        summary="Tous les contrôles sont conformes.",
        root_cause="Aucune anomalie : facture, commande et réception concordent.",
        origin=RecommendationOrigin.RULES,
    )


def fallback_recommendation(reason: str) -> Recommendation:
    """Résultat prudent lorsque l'agent échoue : le dossier va toujours à un humain."""
    return Recommendation(
        action=RecommendedAction.ESCALATE,
        summary="L'enquête automatique n'a pas abouti. Les anomalies sont à examiner à la main.",
        root_cause="Non déterminée.",
        origin=RecommendationOrigin.FALLBACK,
        guardrail_notes=[reason],
    )


def ensure_decision_allowed(
    decision: Decision,
    *,
    role: Role,
    total: Decimal | None,
    anomalies: list[Anomaly],
    comment: str,
    manager_threshold: Decimal,
) -> None:
    justified = len(comment.strip()) >= MIN_JUSTIFICATION_LENGTH
    if decision is not Decision.APPROVE:
        if not justified:
            raise InvalidInputError(
                f"Un commentaire d'au moins {MIN_JUSTIFICATION_LENGTH} caractères est obligatoire."
            )
        return

    codes = {anomaly.code for anomaly in anomalies}
    if total is None:
        raise InvalidInputError("Impossible d'approuver une facture sans montant total.")
    if AnomalyCode.DUPLICATE_INVOICE in codes:
        raise ForbiddenError("Une facture en double ne peut pas être approuvée.")
    if role is not Role.MANAGER and total >= manager_threshold:
        raise ForbiddenError("Ce montant exige l'approbation d'un responsable.")
    if has_blocking(anomalies):
        if role is not Role.MANAGER:
            raise ForbiddenError("Seul un responsable peut passer outre une anomalie bloquante.")
        if not justified:
            raise InvalidInputError(
                "Justifiez l'approbation malgré l'anomalie "
                f"({MIN_JUSTIFICATION_LENGTH} caractères au minimum)."
            )
