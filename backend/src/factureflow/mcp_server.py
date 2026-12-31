"""Serveur MCP : les données internes de l'entreprise, en lecture seule.

L'agent n'a pas d'autre accès au système. Aucun outil ne modifie de donnée ni ne révèle un RIB
complet. Le même serveur peut être branché sur un autre client MCP, comme Claude Desktop.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from factureflow.config import Settings
from factureflow.domain.models import Supplier
from factureflow.domain.rules import format_quantity, mask_rib
from factureflow.infra.db.lookup import ReferenceLookup, received_quantities
from factureflow.infra.db.session import SessionFactory, build_session_factory, read_only_url
from factureflow.infra.db.tables import PurchaseOrderRow

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


def build_server(sessions: SessionFactory, *, host: str = "127.0.0.1", port: int = 8001) -> FastMCP:
    server = FastMCP(
        "factureflow",
        instructions="Données d'achat internes, en lecture seule.",
        host=host,
        port=port,
        stateless_http=True,
        json_response=True,
        log_level="WARNING",
    )

    @contextmanager
    def lookup() -> Iterator[ReferenceLookup]:
        with sessions() as session:
            yield ReferenceLookup(session)

    @server.tool(annotations=READ_ONLY)
    def get_supplier_profile(ice: str | None = None, name: str | None = None) -> dict[str, Any]:
        """Fiche d'un fournisseur enregistré, cherché par ICE (15 chiffres) ou par nom.

        Le RIB est masqué : seuls ses quatre derniers chiffres sont visibles.
        """
        with lookup() as data:
            supplier = data.supplier(ice)
            if supplier:
                return {"found": True, "supplier": _supplier_view(supplier)}
            similar = data.suppliers_named(name) if name else []
            return {"found": False, "similar": [_supplier_view(item) for item in similar]}

    @server.tool(annotations=READ_ONLY)
    def get_purchase_order(po_number: str) -> dict[str, Any]:
        """Bon de commande : prix convenus et, par article, quantités commandées, reçues, déjà
        facturées et restant à facturer."""
        with lookup() as data:
            order = data.order_row(po_number)
            if order is None:
                return {"found": False}
            return {"found": True, "order": _order_view(order, data)}

    @server.tool(annotations=READ_ONLY)
    def find_purchase_orders(supplier_ice: str) -> dict[str, Any]:
        """Dernières commandes d'un fournisseur. Utile si la facture ne cite aucune commande."""
        with lookup() as data:
            orders = data.order_rows_for(supplier_ice)
            return {"orders": [_order_view(order, data) for order in orders]}

    @server.tool(annotations=READ_ONLY)
    def get_goods_receipts(po_number: str) -> dict[str, Any]:
        """Bons de réception d'une commande, avec leurs dates et leurs quantités."""
        with lookup() as data:
            order = data.order_row(po_number)
            if order is None:
                return {"found": False}
            return {
                "found": True,
                "receipts": [
                    {
                        "number": receipt.number,
                        "received_on": receipt.received_on.isoformat(),
                        "lines": [
                            {"sku": line.sku, "quantity": format_quantity(line.quantity)}
                            for line in receipt.lines
                        ],
                    }
                    for receipt in order.receipts
                ],
            }

    @server.tool(annotations=READ_ONLY)
    def search_invoices(supplier_ice: str, invoice_number: str | None = None) -> dict[str, Any]:
        """Factures déjà enregistrées pour un fournisseur, récentes d'abord (20 au plus)."""
        with lookup() as data:
            invoices = data.past_invoices(supplier_ice, number=invoice_number, limit=20)
            return {"invoices": [invoice.model_dump(mode="json") for invoice in invoices]}

    return server


def _supplier_view(supplier: Supplier) -> dict[str, str]:
    return {
        "ice": supplier.ice,
        "name": supplier.name,
        "email": supplier.email,
        "registered_rib": mask_rib(supplier.rib),
    }


def _order_view(order: PurchaseOrderRow, data: ReferenceLookup) -> dict[str, Any]:
    received = received_quantities(order)
    invoiced = data.already_invoiced(order)
    return {
        "number": order.number,
        "supplier": order.supplier.name,
        "supplier_ice": order.supplier.ice,
        "ordered_on": order.ordered_on.isoformat(),
        "lines": [
            {
                "sku": line.sku,
                "description": line.description,
                "unit_price": str(line.unit_price),
                "ordered": format_quantity(line.quantity),
                "received": format_quantity(received.get(line.sku, line.quantity * 0)),
                "already_invoiced": format_quantity(invoiced.get(line.sku, line.quantity * 0)),
                "left_to_invoice": format_quantity(
                    received.get(line.sku, line.quantity * 0)
                    - invoiced.get(line.sku, line.quantity * 0)
                ),
            }
            for line in order.lines
        ],
    }


def build_server_from_settings(settings: Settings, *, host: str, port: int) -> FastMCP:
    url = settings.mcp_database_url or read_only_url(settings.database_url)
    return build_server(build_session_factory(url), host=host, port=port)
