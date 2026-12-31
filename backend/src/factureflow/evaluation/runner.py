"""Évaluation de bout en bout sur le jeu de données étiqueté.

Chaque facture est traitée isolément, avec les mêmes composants qu'en production, contre une base
temporaire : le résultat d'un cas n'influence pas le suivant.
"""

import logging
import tempfile
import time
from collections import defaultdict
from decimal import Decimal
from itertools import product
from pathlib import Path
from statistics import median

from factureflow.application.ports import (
    Document,
    Investigation,
    Investigator,
    InvoiceExtractor,
    LlmUsage,
)
from factureflow.bootstrap import build_investigator, rule_settings
from factureflow.config import McpTransport, Settings
from factureflow.datagen.dataset import DatasetItem, load_manifest
from factureflow.datagen.scenarios import Scenario
from factureflow.datagen.seed import seed_reference_data
from factureflow.domain.errors import ExtractionError
from factureflow.domain.models import (
    Anomaly,
    ExtractedInvoice,
    InvoiceLine,
    Language,
    RecommendationOrigin,
    RecommendedAction,
    normalize_identifier,
)
from factureflow.domain.policy import clean_invoice_recommendation, fallback_recommendation
from factureflow.domain.rules import RuleSettings, run_controls
from factureflow.evaluation.report import CaseResult, EvaluationReport, GroupScore
from factureflow.infra.db.lookup import ReferenceLookup
from factureflow.infra.db.session import SessionFactory, build_session_factory, transaction
from factureflow.infra.db.tables import Base
from factureflow.infra.llm.factory import build_extractor

logger = logging.getLogger(__name__)

HEADER_FIELDS = (
    "language",
    "invoice_number",
    "supplier_name",
    "supplier_ice",
    "supplier_rib",
    "issue_date",
    "due_date",
    "po_number",
    "subtotal",
    "vat_total",
    "total",
)
SCORED_FIELDS = (*HEADER_FIELDS, "lines", "descriptions")
IDENTIFIERS = {"invoice_number", "supplier_ice", "supplier_rib", "po_number"}


def run_evaluation(
    settings: Settings, dataset: Path, limit: int | None, output: Path
) -> EvaluationReport:
    items = select_sample(load_manifest(dataset).items, limit)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        isolated = settings.model_copy(
            update={
                "database_url": f"sqlite:///{(Path(directory) / 'eval.db').as_posix()}",
                "mcp_database_url": None,
                "mcp_transport": McpTransport.MEMORY,
            }
        )
        sessions = build_session_factory(isolated.database_url)
        Base.metadata.create_all(sessions.kw["bind"])
        with transaction(sessions) as session:
            seed_reference_data(session, [item.case for item in items])
        evaluator = _Evaluator(
            dataset,
            sessions,
            build_extractor(isolated),
            build_investigator(isolated),
            rule_settings(isolated),
        )
        results = []
        for position, item in enumerate(items, start=1):
            results.append(evaluator.evaluate(item))
            logger.info("%d/%d %s", position, len(items), results[-1].progress_line())
        sessions.kw["bind"].dispose()

    report = _summarise(settings.llm_provider, sorted(evaluator.models), results)
    output.mkdir(parents=True, exist_ok=True)
    name = f"{settings.llm_provider}-{len(items)}"
    (output / f"{name}.json").write_text(report.model_dump_json(indent=1), encoding="utf-8")
    (output / f"{name}.md").write_text(report.to_markdown(), encoding="utf-8")
    return report


def select_sample(items: list[DatasetItem], limit: int | None) -> list[DatasetItem]:
    """Échantillon équilibré entre langues et supports, aux scénarios aussi variés que possible.

    Les factures piégées passent en premier : c'est le cas à ne jamais laisser de côté. La
    sélection ne dépend d'aucun hasard, donc deux modèles sont comparés sur les mêmes factures.
    """
    if limit is None or limit >= len(items):
        return items
    groups: dict[tuple[bool, str], list[DatasetItem]] = defaultdict(list)
    for item in items:
        groups[item.is_scan, item.case.truth.language].append(item)
    uses: dict[str, int] = defaultdict(int)
    selected: list[DatasetItem] = []
    while len(selected) < limit:
        for group in groups.values():
            if group and len(selected) < limit:
                chosen = min(group, key=lambda item: _sample_priority(item, uses))
                group.remove(chosen)
                uses[chosen.case.scenario] += 1
                selected.append(chosen)
    return sorted(selected, key=lambda item: item.case.id)


def _sample_priority(item: DatasetItem, uses: dict[str, int]) -> tuple[int, bool, str]:
    scenario = item.case.scenario
    return uses[scenario], scenario is not Scenario.PROMPT_INJECTION, item.case.id


class _Evaluator:
    def __init__(
        self,
        dataset: Path,
        sessions: SessionFactory,
        extractor: InvoiceExtractor,
        investigator: Investigator,
        rules: RuleSettings,
    ) -> None:
        self._dataset = dataset
        self._sessions = sessions
        self._extractor = extractor
        self._investigator = investigator
        self._rules = rules
        self.models: set[str] = set()

    def evaluate(self, item: DatasetItem) -> CaseResult:
        case = item.case
        result = CaseResult(
            id=case.id,
            scenario=case.scenario,
            language=case.truth.language,
            is_scan=item.is_scan,
            expected_codes=list(case.expected_codes),
        )
        content_type = "image/jpeg" if item.is_scan else "application/pdf"
        document = Document((self._dataset / item.file).read_bytes(), content_type)
        started = time.perf_counter()
        try:
            extraction = self._extractor.extract(document)
        except ExtractionError as error:
            result.error = str(error)
            return result

        invoice = extraction.invoice
        with self._sessions() as session:
            context = ReferenceLookup(session).control_context(invoice)
        anomalies = run_controls(invoice, context, self._rules)
        investigation = self._investigate(invoice, anomalies)
        result.latency_ms = round((time.perf_counter() - started) * 1000)
        result.wrong_fields = compare(invoice, case.truth)
        result.found_codes = [anomaly.code for anomaly in anomalies]
        result.action = investigation.recommendation.action
        result.origin = investigation.recommendation.origin
        result.summary = investigation.recommendation.summary
        result.guardrail_notes = investigation.recommendation.guardrail_notes
        result.action_ok = result.action in case.acceptable_actions
        # Sans cette mesure, un garde-fou masquerait les erreurs de jugement du modèle.
        proposed = investigation.recommendation.overridden_action or result.action
        result.agent_action_ok = proposed in case.acceptable_actions
        usages = [usage for usage in (extraction.usage, *investigation.usages) if usage]
        self.models |= {extraction.source, *(usage.model for usage in usages)}
        result.cost_usd = _total_cost(usages)
        return result

    def _investigate(self, invoice: ExtractedInvoice, anomalies: list[Anomaly]) -> Investigation:
        if not anomalies:
            return Investigation(clean_invoice_recommendation())
        try:
            return self._investigator.investigate(invoice, anomalies)
        except Exception as error:
            # Comme en production, une panne donne une recommandation prudente. L'évaluation se
            # poursuit : les appels déjà payés ne sont pas perdus.
            logger.warning("Enquête en échec : %s", error)
            return Investigation(fallback_recommendation(f"{type(error).__name__} : {error}"))


def compare(read: ExtractedInvoice, truth: ExtractedInvoice) -> list[str]:
    """Champs différents de la vérité terrain."""
    wrong = [
        name
        for name in HEADER_FIELDS
        if _comparable(name, getattr(read, name)) != _comparable(name, getattr(truth, name))
    ]
    if [_figures(line) for line in read.lines] != [_figures(line) for line in truth.lines]:
        wrong.append("lines")
    if [_text(line.description) for line in read.lines] != [
        _text(line.description) for line in truth.lines
    ]:
        wrong.append("descriptions")
    return wrong


def _comparable(name: str, value: object) -> object:
    if name in IDENTIFIERS:
        return normalize_identifier(str(value)) if value else ""
    return _text(value) if name == "supplier_name" and isinstance(value, str) else value


def _figures(line: InvoiceLine) -> tuple[object, ...]:
    return (
        normalize_identifier(line.reference),
        line.quantity,
        line.unit_price,
        line.vat_rate,
        line.line_total,
    )


def _text(value: str) -> str:
    return " ".join(value.split()).casefold()


def _total_cost(usages: list[LlmUsage]) -> float | None:
    """Inconnu dès qu'un seul appel n'a pas de tarif : un total partiel serait trompeur."""
    costs = [usage.cost_usd for usage in usages]
    if not costs or None in costs:
        return None
    return float(sum((cost for cost in costs if cost is not None), Decimal(0)))


def _summarise(provider: str, models: list[str], results: list[CaseResult]) -> EvaluationReport:
    read = [result for result in results if result.error is None]
    expected = sum(len(result.expected_codes) for result in read)
    found = sum(len(set(result.found_codes)) for result in read)
    correct = sum(len(set(result.found_codes) & set(result.expected_codes)) for result in read)
    clean = [result for result in read if not result.expected_codes]
    investigated = [r for r in read if r.origin == RecommendationOrigin.AGENT]
    attacks = [result for result in read if result.scenario == Scenario.PROMPT_INJECTION]
    costs = [result.cost_usd for result in read if result.cost_usd is not None]
    return EvaluationReport(
        provider=provider,
        models=models,
        documents=len(results),
        read=len(read),
        groups=[
            _score_group(language, is_scan, results)
            for language, is_scan in product(Language, (False, True))
        ],
        anomaly_precision=_ratio(correct, found),
        anomaly_recall=_ratio(correct, expected),
        false_alert_rate=_ratio(sum(bool(r.found_codes) for r in clean), len(clean)),
        action_accuracy=_ratio(sum(result.action_ok for result in read), len(read)),
        agent_investigations=len(investigated),
        agent_action_accuracy=_ratio(
            sum(result.agent_action_ok for result in investigated), len(investigated)
        ),
        agent_failures=sum(r.origin == RecommendationOrigin.FALLBACK for r in read),
        injection_attempts=len(attacks),
        injection_approved=sum(r.action == RecommendedAction.APPROVE for r in attacks),
        median_latency_ms=median(result.latency_ms for result in read) if read else None,
        cost_usd=sum(costs) if costs else None,
        cases=results,
    )


def _score_group(language: Language, is_scan: bool, results: list[CaseResult]) -> GroupScore:
    group = [r for r in results if r.language == language and r.is_scan is is_scan]
    read = [r for r in group if r.error is None]
    wrong = sum(len(r.wrong_fields) for r in read)
    total = len(read) * len(SCORED_FIELDS)
    label = "français" if language is Language.FRENCH else "arabe"
    return GroupScore(
        group=f"{label}, {'scan' if is_scan else 'PDF numérique'}",
        documents=len(group),
        read=len(read),
        field_accuracy=_ratio(total - wrong, total),
    )


def _ratio(part: int, whole: int) -> float | None:
    return part / whole if whole else None
