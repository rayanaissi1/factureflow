from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from factureflow.api.deps import ActorDep, ContainerDep, SessionDep
from factureflow.api.schemas import (
    AuditEventView,
    DecisionRequest,
    InvoiceDetail,
    InvoicePage,
    InvoiceSummary,
    LlmCallView,
)
from factureflow.domain.models import ExtractedInvoice
from factureflow.domain.status import InvoiceStatus
from factureflow.infra.db.invoices import InvoiceRepository
from factureflow.infra.db.tables import InvoiceRow

router = APIRouter(prefix="/invoices", tags=["Factures"])


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def upload(
    file: Annotated[UploadFile, File()], container: ContainerDep, actor: ActorDep
) -> InvoiceSummary:
    """Accepte le document et répond aussitôt. Le traitement se poursuit en arrière-plan."""
    # Un octet de plus que la limite suffit à détecter un fichier trop lourd sans tout lire.
    content = file.file.read(container.settings.max_upload_bytes + 1)
    row = container.intake.receive(content, file.filename or "", actor.username)
    return _summary(row)


@router.get("")
def search(
    session: SessionDep,
    _: ActorDep,
    status: InvoiceStatus | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> InvoicePage:
    page = InvoiceRepository(session).search(status=status, text=q, limit=limit, offset=offset)
    return InvoicePage(items=[_summary(row) for row in page.items], total=page.total)


@router.get("/{invoice_id}")
def detail(invoice_id: str, session: SessionDep, _: ActorDep) -> InvoiceDetail:
    return _detail(session, invoice_id)


@router.get("/{invoice_id}/document")
def document(
    invoice_id: str, session: SessionDep, container: ContainerDep, _: ActorDep
) -> Response:
    row = InvoiceRepository(session).get(invoice_id)
    if row.storage_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aucun document associé.")
    return Response(
        container.storage.load(row.storage_key),
        media_type=row.content_type,
        headers={"Content-Disposition": "inline", "Cache-Control": "private, max-age=300"},
    )


@router.put("/{invoice_id}/extraction", status_code=status.HTTP_202_ACCEPTED)
def correct(
    invoice_id: str, body: ExtractedInvoice, container: ContainerDep, actor: ActorDep
) -> InvoiceDetail:
    container.review.correct(invoice_id, body, actor)
    with container.sessions() as session:
        return _detail(session, invoice_id)


@router.post("/{invoice_id}/retry", status_code=status.HTTP_202_ACCEPTED)
def retry(invoice_id: str, container: ContainerDep, actor: ActorDep) -> InvoiceDetail:
    container.review.retry(invoice_id, actor)
    with container.sessions() as session:
        return _detail(session, invoice_id)


@router.post("/{invoice_id}/decision")
def decide(
    invoice_id: str, body: DecisionRequest, container: ContainerDep, actor: ActorDep
) -> InvoiceDetail:
    container.review.decide(invoice_id, body.decision, body.comment, actor)
    with container.sessions() as session:
        return _detail(session, invoice_id)


def _computed(row: InvoiceRow) -> dict[str, object]:
    return {
        "anomaly_count": len(row.anomalies),
        "recommended_action": (row.recommendation or {}).get("action"),
    }


def _summary(row: InvoiceRow) -> InvoiceSummary:
    return InvoiceSummary.model_validate(row).model_copy(update=_computed(row))


def _detail(session: Session, invoice_id: str) -> InvoiceDetail:
    repository = InvoiceRepository(session)
    row = repository.get(invoice_id)
    history = [AuditEventView.model_validate(event) for event in repository.history(invoice_id)]
    calls = [LlmCallView.model_validate(call) for call in repository.llm_calls(invoice_id)]
    return InvoiceDetail.model_validate(row).model_copy(
        update={**_computed(row), "history": history, "llm_calls": calls}
    )
