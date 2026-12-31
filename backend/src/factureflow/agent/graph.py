"""Graphe LangGraph de l'enquête.

    réfléchir ──► agir ──► réfléchir … ──► conclure
        └──► relancer ──┘ (une seule fois, si le modèle oublie de conclure)

Le nombre d'étapes est borné, et `conclure` applique les garde-fous quoi que le modèle ait écrit.
"""

import json
import operator
import time
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, Field, ValidationError

from factureflow.agent.prompts import NUDGE, SYSTEM_PROMPT, build_case_message
from factureflow.application.ports import LlmUsage
from factureflow.domain.models import (
    Anomaly,
    EmailDraft,
    Evidence,
    ExtractedInvoice,
    Recommendation,
    RecommendedAction,
)
from factureflow.domain.policy import apply_guardrails, fallback_recommendation
from factureflow.infra.llm.pricing import estimate_cost

SUBMIT_TOOL = "submit_recommendation"


class Submission(BaseModel):
    """Remet la recommandation finale et termine l'enquête."""

    action: RecommendedAction
    summary: str = Field(description="Résumé en français, deux phrases au plus")
    root_cause: str = Field(description="Cause la plus probable de l'anomalie")
    evidence: list[Evidence]
    email_draft: EmailDraft | None = Field(
        default=None, description="E-mail au fournisseur, seulement pour REQUEST_CORRECTION"
    )


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    usages: Annotated[list[LlmUsage], operator.add]
    steps: int
    nudged: bool
    submission: Submission | None
    recommendation: Recommendation


def initial_state(invoice: ExtractedInvoice, anomalies: list[Anomaly]) -> AgentState:
    return {
        "messages": [
            SystemMessage(SYSTEM_PROMPT),
            HumanMessage(build_case_message(invoice, anomalies)),
        ],
        "usages": [],
        "steps": 0,
        "nudged": False,
        "submission": None,
    }


def build_graph(
    model: BaseChatModel,
    tools: list[BaseTool],
    anomalies: list[Anomaly],
    *,
    model_name: str,
    max_steps: int,
) -> CompiledStateGraph:
    tools_by_name = {tool.name: tool for tool in tools}
    submit = StructuredTool.from_function(
        func=lambda **_: "ok",
        name=SUBMIT_TOOL,
        description=Submission.__doc__ or "",
        args_schema=Submission,
    )
    bound_model = model.bind_tools([*tools, submit])

    async def think(state: AgentState) -> dict[str, Any]:
        started = time.perf_counter()
        reply = await bound_model.ainvoke(state["messages"])
        latency_ms = round((time.perf_counter() - started) * 1000)
        assert isinstance(reply, AIMessage)  # noqa: S101
        return {
            "messages": [reply],
            "steps": state["steps"] + 1,
            "usages": [_usage(reply, model_name, latency_ms)],
        }

    async def act(state: AgentState) -> dict[str, Any]:
        reply = state["messages"][-1]
        assert isinstance(reply, AIMessage)  # noqa: S101
        results: list[ToolMessage] = []
        submission: Submission | None = None
        for call in reply.tool_calls:
            if call["name"] == SUBMIT_TOOL:
                try:
                    submission = Submission.model_validate(call["args"])
                    results.append(_tool_message(call, "Recommandation reçue."))
                except ValidationError as error:
                    problem = f"Recommandation invalide : {_explain(error)}"
                    results.append(_tool_message(call, problem, failed=True))
            else:
                results.append(await _call_tool(tools_by_name, call))
        return {"messages": results, "submission": submission}

    async def nudge(state: AgentState) -> dict[str, Any]:
        return {"messages": [HumanMessage(NUDGE)], "nudged": True}

    async def conclude(state: AgentState) -> dict[str, Any]:
        submission = state.get("submission")
        if submission is None:
            reason = "L'agent n'a pas remis de conclusion exploitable."
            return {"recommendation": fallback_recommendation(reason)}
        draft = Recommendation(**submission.model_dump())
        consulted = _consulted_tools(state["messages"])
        return {"recommendation": apply_guardrails(draft, anomalies, consulted)}

    def after_think(state: AgentState) -> Literal["act", "nudge", "conclude"]:
        reply = state["messages"][-1]
        if isinstance(reply, AIMessage) and reply.tool_calls:
            return "act"
        exhausted = state["nudged"] or state["steps"] >= max_steps
        return "conclude" if exhausted else "nudge"

    def after_act(state: AgentState) -> Literal["think", "conclude"]:
        finished = state.get("submission") is not None or state["steps"] >= max_steps
        return "conclude" if finished else "think"

    graph = StateGraph(AgentState)
    graph.add_node("think", think)
    graph.add_node("act", act)
    graph.add_node("nudge", nudge)
    graph.add_node("conclude", conclude)
    graph.add_edge(START, "think")
    graph.add_conditional_edges("think", after_think)
    graph.add_conditional_edges("act", after_act)
    graph.add_edge("nudge", "think")
    graph.add_edge("conclude", END)
    return graph.compile()


def build_trace(messages: list[AnyMessage]) -> list[dict[str, Any]]:
    """Résume l'enquête pour l'interface : ce que l'agent a consulté, et ce qu'il a obtenu."""
    results = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    return [
        {
            "tool": call["name"],
            "arguments": call["args"],
            "result": str(results[call["id"]].content) if call["id"] in results else "",
            "failed": call["id"] in results and results[call["id"]].status == "error",
        }
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
        if call["name"] != SUBMIT_TOOL
    ]


async def _call_tool(tools: dict[str, BaseTool], call: ToolCall) -> ToolMessage:
    """Exécute un outil. Une erreur revient au modèle, qui peut alors changer d'approche."""
    tool = tools.get(call["name"])
    if tool is None:
        return _tool_message(call, f"Outil inconnu : {call['name']}.", failed=True)
    try:
        output = await tool.ainvoke(call["args"])
    except Exception as error:
        return _tool_message(call, f"Échec de l'outil : {type(error).__name__}.", failed=True)
    return _tool_message(call, _as_text(output))


def _tool_message(call: ToolCall, content: str, *, failed: bool = False) -> ToolMessage:
    return ToolMessage(
        content=content,
        name=call["name"],
        tool_call_id=call["id"] or "",
        status="error" if failed else "success",
    )


def _as_text(output: Any) -> str:
    if isinstance(output, str):
        return output
    if isinstance(output, list):
        texts = [item["text"] for item in output if isinstance(item, dict) and "text" in item]
        if texts:
            return "\n".join(texts)
    return json.dumps(output, ensure_ascii=False, default=str)


def _consulted_tools(messages: list[AnyMessage]) -> set[str]:
    return {
        message.name or ""
        for message in messages
        if isinstance(message, ToolMessage) and message.status == "success"
    } - {SUBMIT_TOOL}


def _usage(reply: AIMessage, model_name: str, latency_ms: int) -> LlmUsage:
    tokens = reply.usage_metadata
    input_tokens = tokens["input_tokens"] if tokens else 0
    output_tokens = tokens["output_tokens"] if tokens else 0
    return LlmUsage(
        step="investigation",
        model=model_name,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        cost_usd=estimate_cost(model_name, input_tokens, output_tokens),
    )


def _explain(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(map(str, item['loc']))} : {item['msg']}" for item in error.errors()[:5]
    )
