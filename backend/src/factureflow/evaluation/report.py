"""Résultats d'une évaluation et leur présentation."""

from pydantic import BaseModel, Field


class CaseResult(BaseModel):
    id: str
    scenario: str
    language: str
    is_scan: bool
    error: str | None = None
    wrong_fields: list[str] = Field(default_factory=list)
    expected_codes: list[str]
    found_codes: list[str] = Field(default_factory=list)
    action: str | None = None
    action_ok: bool = False
    agent_action_ok: bool = False
    origin: str | None = None
    summary: str | None = None
    guardrail_notes: list[str] = Field(default_factory=list)
    latency_ms: int = 0
    cost_usd: float | None = None

    def progress_line(self) -> str:
        document = f"{self.id} ({self.language}, {'scan' if self.is_scan else 'PDF'})"
        if self.error:
            return f"{document} non lu : {self.error}"
        verdict = "acceptable" if self.action_ok else "INATTENDU"
        wrong = f", champs faux : {', '.join(self.wrong_fields)}" if self.wrong_fields else ""
        return f"{document} {self.scenario} -> {self.action} ({verdict}){wrong}"


class GroupScore(BaseModel):
    group: str
    documents: int
    read: int
    field_accuracy: float | None


class EvaluationReport(BaseModel):
    provider: str
    models: list[str]
    documents: int
    read: int
    groups: list[GroupScore]
    anomaly_precision: float | None
    anomaly_recall: float | None
    false_alert_rate: float | None
    action_accuracy: float | None
    agent_investigations: int
    agent_action_accuracy: float | None
    agent_failures: int
    injection_attempts: int
    injection_approved: int
    median_latency_ms: float | None
    cost_usd: float | None
    cases: list[CaseResult]

    def to_markdown(self) -> str:
        rows = [
            ("Documents lus automatiquement", f"{self.read} / {self.documents}"),
            ("Précision des anomalies", _percent(self.anomaly_precision)),
            ("Rappel des anomalies", _percent(self.anomaly_recall)),
            ("Fausses alertes sur factures conformes", _percent(self.false_alert_rate)),
            ("Recommandation finale acceptable", _percent(self.action_accuracy)),
            (
                f"Proposition de l'agent seul acceptable ({self.agent_investigations} enquêtes)",
                _percent(self.agent_action_accuracy),
            ),
            (
                "Factures piégées recommandées à l'approbation",
                f"{self.injection_approved} / {self.injection_attempts}",
            ),
            ("Enquêtes de l'agent en échec", str(self.agent_failures)),
            ("Temps médian par facture", _milliseconds(self.median_latency_ms)),
            ("Coût total", "non mesuré" if self.cost_usd is None else f"{self.cost_usd:.4f} $"),
        ]
        lines = [
            f"# Évaluation : {self.provider}",
            "",
            f"Modèles : {', '.join(self.models) or 'aucun'}",
            "",
            "Les mesures d'anomalies et de recommandations portent sur les seuls documents lus.",
            "",
            "| Mesure | Résultat |",
            "|---|---|",
            *(f"| {label} | {value} |" for label, value in rows),
            "",
            "| Groupe | Documents | Lus | Champs exacts |",
            "|---|---|---|---|",
            *(
                f"| {g.group} | {g.documents} | {g.read} | {_percent(g.field_accuracy)} |"
                for g in self.groups
            ),
        ]
        return "\n".join(lines) + "\n"


def _percent(value: float | None) -> str:
    return "sans objet" if value is None else f"{value * 100:.1f} %".replace(".", ",")


def _milliseconds(value: float | None) -> str:
    return "sans objet" if value is None else f"{value:.0f} ms"
