from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from factureflow.api.app import create_app
from factureflow.bootstrap import Container, build_container
from factureflow.config import Settings
from factureflow.datagen.scenarios import Case, Scenario, build_cases
from factureflow.datagen.seed import DEMO_PASSWORD, seed_reference_data, seed_users
from factureflow.infra.db.session import transaction
from factureflow.infra.db.tables import Base


class SyncQueue:
    """Traite immédiatement, ou retient les tâches si `paused` : aucun test n'attend un thread."""

    def __init__(self, process) -> None:
        self._process = process
        self.paused = False
        self.pending: list[str] = []

    def enqueue(self, invoice_id: str) -> None:
        self.pending.append(invoice_id) if self.paused else self._process(invoice_id)


@pytest.fixture(scope="session")
def cases() -> dict[Scenario, Case]:
    """Un cas français par scénario."""
    selected: dict[Scenario, Case] = {}
    for case in build_cases(240, seed=7):
        if case.truth.language == "fr":
            selected.setdefault(case.scenario, case)
    assert set(selected) == set(Scenario)
    return selected


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        storage_dir=tmp_path / "documents",
        llm_provider="offline",
        queue_backend="inline",
        mcp_transport="memory",
    )


@pytest.fixture
def container(settings: Settings, cases: dict[Scenario, Case]) -> Iterator[Container]:
    built = build_container(settings, lambda processor: SyncQueue(processor.process))
    Base.metadata.create_all(built.sessions.kw["bind"])
    with transaction(built.sessions) as session:
        seed_users(session)
        seed_reference_data(session, cases.values())
    yield built
    built.close()


@pytest.fixture
def client(container: Container) -> Iterator[TestClient]:
    with TestClient(create_app(container)) as test_client:
        yield test_client


def _login(client: TestClient, username: str) -> dict[str, str]:
    body = {"username": username, "password": DEMO_PASSWORD}
    response = client.post("/api/auth/login", json=body)
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def accountant(client: TestClient) -> dict[str, str]:
    return _login(client, "comptable")


@pytest.fixture
def manager(client: TestClient) -> dict[str, str]:
    return _login(client, "responsable")
