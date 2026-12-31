"""Création du moteur SQL et des sessions."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

SessionFactory = sessionmaker[Session]


def build_engine(database_url: str) -> Engine:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite":
        return create_engine(url, pool_pre_ping=True)

    if url.database and not url.database.startswith("file:"):
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15})
    event.listen(engine, "connect", _enable_foreign_keys)
    return engine


def build_session_factory(database_url: str) -> SessionFactory:
    return sessionmaker(build_engine(database_url), expire_on_commit=False)


def read_only_url(database_url: str) -> str:
    """Ouvre SQLite en lecture seule. Avec PostgreSQL, c'est le rôle de connexion qui l'impose."""
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database:
        return database_url
    path = Path(url.database).resolve().as_posix()
    return f"sqlite:///file:{path}?mode=ro&uri=true"


@contextmanager
def transaction(factory: SessionFactory) -> Iterator[Session]:
    """Valide si tout réussit, annule sinon."""
    with factory() as session, session.begin():
        yield session


def _enable_foreign_keys(connection: sqlite3.Connection, _: object) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
