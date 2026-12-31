"""Parcours complets par l'API, du dépôt à la décision."""

import random

import pytest

from factureflow.datagen.render import render_pdf, simulate_scan
from factureflow.datagen.scenarios import Scenario
from factureflow.domain.status import InvoiceStatus
from factureflow.infra.db.invoices import InvoiceRepository

COMMENT = "Vérifié avec le service achats."


def upload(client, headers, content: bytes, name: str = "facture.pdf"):
    return client.post("/api/invoices", files={"file": (name, content)}, headers=headers)


@pytest.fixture
def send(client, accountant, cases):
    """Envoie la facture d'un scénario et renvoie son détail après traitement."""

    def run(scenario: Scenario, seed: int = 1) -> dict:
        pdf = render_pdf(cases[scenario].truth, random.Random(seed))
        response = upload(client, accountant, pdf)
        assert response.status_code == 202, response.text
        return client.get(f"/api/invoices/{response.json()['id']}", headers=accountant).json()

    return run


def decide(client, headers, invoice, decision, comment=""):
    body = {"decision": decision, "comment": comment}
    return client.post(f"/api/invoices/{invoice['id']}/decision", json=body, headers=headers)


@pytest.mark.parametrize("scenario", list(Scenario))
def test_every_scenario_end_to_end(send, cases, scenario):
    invoice = send(scenario)
    assert invoice["status"] == InvoiceStatus.AWAITING_REVIEW
    assert {a["code"] for a in invoice["anomalies"]} == set(cases[scenario].expected_codes)
    assert invoice["recommendation"]["action"] in cases[scenario].acceptable_actions


def test_clean_invoice_is_approved_and_audited(client, accountant, send):
    invoice = send(Scenario.CLEAN)
    assert invoice["recommendation"]["origin"] == "RULES"
    assert invoice["llm_calls"] == []
    response = decide(client, accountant, invoice, "APPROVE")
    assert response.json()["status"] == "APPROVED"
    assert [event["action"] for event in response.json()["history"]] == [
        "UPLOADED",
        "AWAITING_REVIEW",
        "APPROVE",
    ]
    assert decide(client, accountant, invoice, "REJECT", COMMENT).status_code == 409


def test_only_a_manager_overrides_a_blocking_anomaly(client, accountant, manager, send):
    invoice = send(Scenario.PRICE_INCREASE)
    assert decide(client, accountant, invoice, "APPROVE", COMMENT).status_code == 403
    assert decide(client, manager, invoice, "APPROVE").status_code == 422
    assert decide(client, manager, invoice, "APPROVE", COMMENT).status_code == 200


def test_approval_rechecks_against_invoices_approved_meanwhile(client, manager, send):
    first = send(Scenario.CLEAN, seed=1)
    # Même facture, autre mise en page : le fichier diffère, le doublon est détecté à l'analyse.
    second = send(Scenario.CLEAN, seed=2)
    assert "DUPLICATE_INVOICE" in {a["code"] for a in second["anomalies"]}
    # La première a été analysée avant l'arrivée de la seconde : son approbation est revérifiée.
    assert decide(client, manager, first, "APPROVE").status_code == 409
    assert decide(client, manager, second, "REJECT", COMMENT).status_code == 200
    detail = client.get(f"/api/invoices/{first['id']}", headers=manager).json()
    assert "DUPLICATE_INVOICE" in {a["code"] for a in detail["anomalies"]}


def test_correction_reruns_the_controls(client, accountant, send):
    invoice = send(Scenario.TOTAL_ERROR)
    extraction = invoice["extraction"]
    extraction["total"] = str(float(extraction["subtotal"]) + float(extraction["vat_total"]))
    response = client.put(
        f"/api/invoices/{invoice['id']}/extraction", json=extraction, headers=accountant
    )
    assert response.status_code == 202
    assert response.json()["anomalies"] == []
    assert response.json()["corrected_fields"] == ["total"]
    assert response.json()["extraction_source"] == "human:comptable"


def test_unreadable_scan_can_be_completed_by_hand(client, accountant, cases):
    truth = cases[Scenario.CLEAN].truth
    scan = simulate_scan(render_pdf(truth, random.Random(1)), random.Random(1))
    invoice_id = upload(client, accountant, scan, "scan.jpg").json()["id"]
    url = f"/api/invoices/{invoice_id}"
    failed = client.get(url, headers=accountant).json()
    assert failed["status"] == "FAILED"
    assert "hors ligne" in failed["error"]
    completed = client.put(
        f"{url}/extraction", json=truth.model_dump(mode="json"), headers=accountant
    ).json()
    assert completed["status"] == "AWAITING_REVIEW"
    assert completed["anomalies"] == []


def test_uploads_are_checked(client, accountant, container, cases):
    pdf = render_pdf(cases[Scenario.CLEAN].truth, random.Random(1))
    assert upload(client, accountant, b"MZ programme", "facture.pdf").status_code == 422
    too_big = b"%PDF-" + b"0" * container.settings.max_upload_bytes
    assert upload(client, accountant, too_big).status_code == 422
    created = upload(client, accountant, pdf, "../../etc/passwd.pdf")
    assert created.json()["filename"] == "passwd.pdf"
    assert upload(client, accountant, pdf).status_code == 409
    # Les fichiers refusés n'ont laissé aucune trace sur le disque.
    assert len(list(container.settings.storage_dir.iterdir())) == 1


def test_authentication_is_required(client):
    for path in ("/api/invoices", "/api/metrics", "/api/invoices/x/document"):
        assert client.get(path).status_code == 401
    bad = {"username": "comptable", "password": "faux"}
    assert client.post("/api/auth/login", json=bad).status_code == 401
    assert client.get("/health/ready").status_code == 200


def test_document_list_and_metrics(client, accountant, send, cases):
    invoice = send(Scenario.PRICE_INCREASE)
    document = client.get(f"/api/invoices/{invoice['id']}/document", headers=accountant)
    assert document.content.startswith(b"%PDF-")
    number = cases[Scenario.PRICE_INCREASE].truth.invoice_number
    page = client.get("/api/invoices", params={"q": number}, headers=accountant).json()
    assert page["total"] == 1
    assert page["items"][0]["anomaly_count"] == 1
    decide(client, accountant, invoice, "REQUEST_CORRECTION", COMMENT)
    metrics = client.get("/api/metrics", headers=accountant).json()
    assert metrics["agreement_rate"] == 1
    assert float(metrics["contested_amount"]) > 0


def test_a_task_delivered_twice_runs_once(client, accountant, container, cases):
    container.queue.paused = True
    pdf = render_pdf(cases[Scenario.CLEAN].truth, random.Random(1))
    invoice_id = upload(client, accountant, pdf).json()["id"]
    assert container.queue.pending == [invoice_id]
    container.processor.process(invoice_id)
    container.processor.process(invoice_id)
    with container.sessions() as session:
        actions = [event.action for event in InvoiceRepository(session).history(invoice_id)]
    assert actions == ["UPLOADED", "AWAITING_REVIEW"]


def test_agent_failure_still_shows_the_anomalies(send, container, monkeypatch):
    def fail(*_):
        raise TimeoutError

    monkeypatch.setattr(container.processor._investigator, "investigate", fail)
    invoice = send(Scenario.VAT_ERROR)
    assert invoice["status"] == "AWAITING_REVIEW"
    assert invoice["anomalies"][0]["code"] == "VAT_MISMATCH"
    assert invoice["recommendation"]["origin"] == "FALLBACK"
