from fastapi import APIRouter
from sqlalchemy import text

from factureflow.api.deps import ActorDep, SessionDep
from factureflow.application.metrics import Metrics, compute_metrics

router = APIRouter()


@router.get("/api/metrics", tags=["Pilotage"])
def metrics(session: SessionDep, _: ActorDep) -> Metrics:
    return compute_metrics(session)


@router.get("/health/live", tags=["Santé"])
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready", tags=["Santé"])
def ready(session: SessionDep) -> dict[str, str]:
    session.execute(text("SELECT 1"))
    return {"status": "ok"}
