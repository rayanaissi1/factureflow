"""Exécution des migrations. L'adresse de la base vient de la configuration de l'application."""

from typing import Any, Literal

from alembic import context

from factureflow.config import get_settings
from factureflow.infra.db.session import build_engine
from factureflow.infra.db.tables import Base, UtcDateTime


def render_item(kind: str, item: Any, _: Any) -> str | Literal[False]:
    """Écrit un type SQLAlchemy standard : une migration ne doit pas dépendre du code applicatif."""
    if kind == "type" and isinstance(item, UtcDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run() -> None:
    engine = build_engine(get_settings().database_url)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            render_as_batch=connection.dialect.name == "sqlite",
            compare_type=True,
            render_item=render_item,
        )
        with context.begin_transaction():
            context.run_migrations()


run()
