"""Modèle de conversation déterministe, sans réseau ni clé.

Il parcourt le même graphe et les mêmes outils qu'un vrai modèle, en suivant un arbre de décision
écrit à la main. Il rend les tests reproductibles et sert de référence basse aux évaluations : un
modèle de langage n'a d'intérêt que s'il explique mieux que lui.
"""

import json
import re
from typing import Any
from uuid import uuid4

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolCall, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from factureflow.domain.models import AnomalyCode, Language, RecommendedAction
from factureflow.domain.policy import INVOICE_SOURCE

_SECTION = "<{0}>\n(.*?)\n</{0}>"
_ESCALATE = {
    AnomalyCode.BANK_ACCOUNT_CHANGED,
    AnomalyCode.BANK_ACCOUNT_UNCLEAR,
    AnomalyCode.SUSPICIOUS_CONTENT,
    AnomalyCode.UNKNOWN_SUPPLIER,
    AnomalyCode.PO_NOT_FOUND,
    AnomalyCode.PO_SUPPLIER_MISMATCH,
    AnomalyCode.PROBABLE_DUPLICATE,
    AnomalyCode.MISSING_FIELD,
}


class OfflineInvestigatorModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "offline-investigator"

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        case = next(str(m.content) for m in messages if isinstance(m, HumanMessage))
        invoice = _read_section(case, "facture")
        anomalies = _read_section(case, "anomalies")
        tool_results = [m for m in messages if isinstance(m, ToolMessage)]
        calls = (
            [_submission(invoice, anomalies, tool_results)]
            if tool_results
            else _lookups(invoice, anomalies)
        )
        reply = AIMessage(content="", tool_calls=calls)
        return ChatResult(generations=[ChatGeneration(message=reply)])


def _lookups(invoice: dict[str, Any], anomalies: list[dict[str, Any]]) -> list[ToolCall]:
    ice = invoice.get("supplier_ice") or ""
    codes = {anomaly["code"] for anomaly in anomalies}
    calls = [
        _call("get_supplier_profile", ice=ice, name=invoice.get("supplier_name") or ""),
        _call("get_purchase_order", po_number=invoice["po_number"])
        if invoice.get("po_number")
        else _call("find_purchase_orders", supplier_ice=ice),
    ]
    if codes & {AnomalyCode.DUPLICATE_INVOICE, AnomalyCode.PROBABLE_DUPLICATE}:
        calls.append(_call("search_invoices", supplier_ice=ice))
    return calls


def _submission(
    invoice: dict[str, Any], anomalies: list[dict[str, Any]], results: list[ToolMessage]
) -> ToolCall:
    action = _choose_action({anomaly["code"] for anomaly in anomalies})
    reasons = " ".join(anomaly["message"] for anomaly in anomalies)
    evidence = [
        {"source": INVOICE_SOURCE, "finding": _describe(anomaly)} for anomaly in anomalies
    ] + [
        {"source": result.name, "finding": "Donnée interne consultée pour le rapprochement."}
        for result in results
        if result.status == "success"
    ]
    return _call(
        "submit_recommendation",
        action=action,
        summary=reasons,
        root_cause=f"Anomalie principale : {anomalies[0]['message']}",
        evidence=evidence,
        email_draft=_email(invoice, anomalies)
        if action is RecommendedAction.REQUEST_CORRECTION
        else None,
    )


def _choose_action(codes: set[str]) -> RecommendedAction:
    if AnomalyCode.DUPLICATE_INVOICE in codes:
        return RecommendedAction.REJECT
    if codes & _ESCALATE:
        return RecommendedAction.ESCALATE
    return RecommendedAction.REQUEST_CORRECTION


def _describe(anomaly: dict[str, Any]) -> str:
    details = [
        f"{label} : {anomaly[key]}"
        for key, label in (("expected", "attendu"), ("actual", "constaté"))
        if anomaly.get(key)
    ]
    return " ".join([anomaly["message"], f"({', '.join(details)})" if details else ""]).strip()


def _email(invoice: dict[str, Any], anomalies: list[dict[str, Any]]) -> dict[str, str]:
    number = invoice.get("invoice_number") or "?"
    points = "\n".join(f"- {_describe(anomaly)}" for anomaly in anomalies)
    if invoice.get("language") == Language.ARABIC:
        return {
            "subject": f"طلب تصحيح الفاتورة {number}",
            "body": (
                f"السلام عليكم،\n\nلاحظنا الاختلافات التالية في الفاتورة {number} :\n{points}\n\n"
                "نرجو منكم إرسال فاتورة مصححة. وشكرا."
            ),
        }
    return {
        "subject": f"Demande de correction de la facture {number}",
        "body": (
            f"Bonjour,\n\nNous avons relevé les écarts suivants sur la facture {number} :\n"
            f"{points}\n\nMerci de nous adresser une facture corrigée.\n\nCordialement,"
        ),
    }


def _read_section(text: str, name: str) -> Any:
    match = re.search(_SECTION.format(name), text, re.DOTALL)
    if match is None:
        raise ValueError(f"Section <{name}> absente du dossier.")
    return json.loads(match.group(1))


def _call(tool: str, **arguments: Any) -> ToolCall:
    return ToolCall(name=tool, args=arguments, id=f"call_{uuid4().hex[:12]}", type="tool_call")
