"""Application FastAPI."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from factureflow import __doc__ as project_description
from factureflow.api.routes import auth, invoices, system
from factureflow.bootstrap import Container, build_container
from factureflow.config import QueueBackend, get_settings
from factureflow.domain.errors import (
    ConflictError,
    DomainError,
    ForbiddenError,
    NotFoundError,
)

_HTTP_STATUS: dict[type[DomainError], int] = {
    NotFoundError: status.HTTP_404_NOT_FOUND,
    ConflictError: status.HTTP_409_CONFLICT,
    ForbiddenError: status.HTTP_403_FORBIDDEN,
}


def create_app(container: Container | None = None) -> FastAPI:
    active = container or build_container(get_settings())
    settings = active.settings
    logging.basicConfig(level=settings.log_level)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if settings.queue_backend is QueueBackend.INLINE:
            # Sans Celery, c'est au démarrage que l'on reprend les traitements interrompus.
            active.intake.requeue_stuck()
        yield
        active.close()

    app = FastAPI(title="FactureFlow", description=project_description or "", lifespan=lifespan)
    app.state.container = active
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.middleware("http")(_add_security_headers)
    app.add_exception_handler(DomainError, _handle_domain_error)
    app.include_router(auth.router, prefix="/api")
    app.include_router(invoices.router, prefix="/api")
    app.include_router(system.router)
    return app


async def _add_security_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


async def _handle_domain_error(_: Request, error: Exception) -> JSONResponse:
    code = next(
        (http for kind, http in _HTTP_STATUS.items() if isinstance(error, kind)),
        status.HTTP_422_UNPROCESSABLE_CONTENT,
    )
    return JSONResponse({"detail": str(error)}, status_code=code)
