"""Cycle de vie d'une facture et décisions possibles."""

from enum import StrEnum

from factureflow.domain.errors import ConflictError


class InvoiceStatus(StrEnum):
    RECEIVED = "RECEIVED"
    PROCESSING = "PROCESSING"
    AWAITING_REVIEW = "AWAITING_REVIEW"
    FAILED = "FAILED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CORRECTION_REQUESTED = "CORRECTION_REQUESTED"


class Decision(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    REQUEST_CORRECTION = "REQUEST_CORRECTION"

    @property
    def resulting_status(self) -> InvoiceStatus:
        return _STATUS_BY_DECISION[self]


class Role(StrEnum):
    ACCOUNTANT = "ACCOUNTANT"
    MANAGER = "MANAGER"


_STATUS_BY_DECISION = {
    Decision.APPROVE: InvoiceStatus.APPROVED,
    Decision.REJECT: InvoiceStatus.REJECTED,
    Decision.REQUEST_CORRECTION: InvoiceStatus.CORRECTION_REQUESTED,
}

_TRANSITIONS: dict[InvoiceStatus, frozenset[InvoiceStatus]] = {
    InvoiceStatus.RECEIVED: frozenset({InvoiceStatus.PROCESSING}),
    InvoiceStatus.PROCESSING: frozenset({InvoiceStatus.AWAITING_REVIEW, InvoiceStatus.FAILED}),
    # Retour à RECEIVED : relance, ou correction manuelle des données extraites.
    InvoiceStatus.FAILED: frozenset({InvoiceStatus.RECEIVED, InvoiceStatus.REJECTED}),
    InvoiceStatus.AWAITING_REVIEW: frozenset(
        {InvoiceStatus.RECEIVED, *_STATUS_BY_DECISION.values()}
    ),
    InvoiceStatus.APPROVED: frozenset(),
    InvoiceStatus.REJECTED: frozenset(),
    InvoiceStatus.CORRECTION_REQUESTED: frozenset(),
}


def ensure_transition(current: InvoiceStatus, target: InvoiceStatus) -> None:
    if target not in _TRANSITIONS[current]:
        raise ConflictError(f"Passage impossible de l'état {current} à l'état {target}.")
