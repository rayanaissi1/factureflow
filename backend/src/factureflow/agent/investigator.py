"""Relie le graphe aux outils MCP et le présente comme un `Investigator`."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp import ClientSession
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session

from factureflow.agent.graph import build_graph, build_trace, initial_state
from factureflow.application.ports import Investigation
from factureflow.domain.models import Anomaly, ExtractedInvoice

logger = logging.getLogger(__name__)

ToolSource = Callable[[], AbstractAsyncContextManager[list[BaseTool]]]


def in_memory_tools(server: FastMCP) -> ToolSource:
    """Parle le protocole MCP avec un serveur du même processus, sans ouvrir de port."""

    @asynccontextmanager
    async def connect() -> AsyncIterator[list[BaseTool]]:
        async with create_connected_server_and_client_session(server) as session:
            yield await _load_tools(session)

    return connect


def http_tools(url: str) -> ToolSource:
    @asynccontextmanager
    async def connect() -> AsyncIterator[list[BaseTool]]:
        client = MultiServerMCPClient({"factureflow": {"transport": "streamable_http", "url": url}})
        async with client.session("factureflow") as session:
            yield await _load_tools(session)

    return connect


async def _load_tools(session: ClientSession) -> list[BaseTool]:
    # Par défaut, une erreur d'outil revient comme un résultat normal : l'agent pourrait la citer
    # comme preuve. Levée en exception, elle est marquée en échec par le graphe.
    return await load_mcp_tools(session, handle_tool_errors=False)


class LangGraphInvestigator:
    def __init__(
        self,
        model: BaseChatModel,
        tools: ToolSource,
        *,
        model_name: str,
        max_steps: int = 8,
        callbacks: list[Any] | None = None,
    ) -> None:
        self._model = model
        self._tools = tools
        self._model_name = model_name
        self._max_steps = max_steps
        self._callbacks = callbacks or []

    def investigate(self, invoice: ExtractedInvoice, anomalies: list[Anomaly]) -> Investigation:
        return asyncio.run(self.ainvestigate(invoice, anomalies))

    async def ainvestigate(
        self, invoice: ExtractedInvoice, anomalies: list[Anomaly]
    ) -> Investigation:
        async with self._tools() as tools:
            graph = build_graph(
                self._model,
                tools,
                anomalies,
                model_name=self._model_name,
                max_steps=self._max_steps,
            )
            state = await graph.ainvoke(
                initial_state(invoice, anomalies),
                {
                    # Trois passages au plus par étape (réfléchir, agir, relancer).
                    "recursion_limit": 3 * self._max_steps + 5,
                    "callbacks": self._callbacks,
                    "run_name": "enquete-facture",
                },
            )
        return Investigation(
            recommendation=state["recommendation"],
            trace=build_trace(state["messages"]),
            usages=state["usages"],
        )
