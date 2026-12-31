"""Dépendances partagées par les routes."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from factureflow.application.review import Actor
from factureflow.bootstrap import Container
from factureflow.domain.status import Role
from factureflow.infra.db.tables import UserRow
from factureflow.infra.security import read_token

_bearer = HTTPBearer(auto_error=False)


def get_container(request: Request) -> Container:
    return request.app.state.container


ContainerDep = Annotated[Container, Depends(get_container)]


def get_session(container: ContainerDep) -> Iterator[Session]:
    with container.sessions() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def get_actor(
    container: ContainerDep,
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Actor:
    """Relit le rôle en base à chaque requête : un changement de droits est immédiat."""
    secret = container.settings.jwt_secret.get_secret_value()
    username = read_token(credentials.credentials, secret) if credentials else None
    user = session.scalar(select(UserRow).where(UserRow.username == username)) if username else None
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Connexion requise.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return Actor(username=user.username, role=Role(user.role))


ActorDep = Annotated[Actor, Depends(get_actor)]
