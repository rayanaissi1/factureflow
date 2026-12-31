from decimal import Decimal

from factureflow.agent.investigator import LangGraphInvestigator
from factureflow.datagen.dataset import DatasetItem, generate_dataset
from factureflow.datagen.scenarios import Scenario, build_cases
from factureflow.evaluation.runner import compare, run_evaluation, select_sample


def test_evaluation_end_to_end(settings, tmp_path):
    generate_dataset(tmp_path / "data", count=36)
    report = run_evaluation(settings, tmp_path / "data", None, tmp_path / "out")
    # Le mode hors ligne ne lit aucun scan : ces documents doivent apparaître comme non lus.
    assert report.read == sum(not case.is_scan for case in report.cases)
    assert report.anomaly_recall == 1
    assert report.false_alert_rate == 0
    assert report.injection_approved == 0
    assert report.cost_usd is None or report.cost_usd == 0
    assert (tmp_path / "out" / "offline-36.md").exists()


def test_sample_covers_every_group_and_the_attack():
    # Un scan sur quatre. Inutile de dessiner les documents pour tester la sélection.
    items = [
        DatasetItem(file=case.id, is_scan=index % 4 == 0, case=case)
        for index, case in enumerate(build_cases(60))
    ]
    sample = select_sample(items, 10)
    assert len({item.case.id for item in sample}) == 10
    assert {(i.is_scan, i.case.truth.language) for i in sample} == {
        (scan, language) for scan in (True, False) for language in ("fr", "ar")
    }
    assert len({item.case.scenario for item in sample}) >= 8
    assert Scenario.PROMPT_INJECTION in {item.case.scenario for item in sample}
    assert sample == select_sample(items, 10)


def test_agent_failure_does_not_lose_the_evaluation(settings, tmp_path, monkeypatch):
    def fail(*_):
        raise TimeoutError

    monkeypatch.setattr(LangGraphInvestigator, "investigate", fail)
    generate_dataset(tmp_path / "data", count=12)
    report = run_evaluation(settings, tmp_path / "data", None, tmp_path / "out")
    assert len(report.cases) == 12
    assert report.agent_failures > 0


def test_comparison_reports_only_real_differences(cases):
    truth = cases[Scenario.CLEAN].truth
    read = truth.model_copy(deep=True)
    read.invoice_number = truth.invoice_number.replace("-", " ").lower()
    assert compare(read, truth) == []
    read.total += Decimal(1)
    read.lines[0].quantity += 1
    assert compare(read, truth) == ["total", "lines"]


def test_dataset_is_reproducible(tmp_path):
    first = generate_dataset(tmp_path / "a", count=6)
    second = generate_dataset(tmp_path / "b", count=6)
    assert first == second
    for item in first.items:
        assert (tmp_path / "a" / item.file).read_bytes() == (
            tmp_path / "b" / item.file
        ).read_bytes()
