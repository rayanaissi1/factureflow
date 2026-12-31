"""Estimation du coût des appels, en dollars par million de tokens (entrée, sortie).

Tarifs relevés en décembre 2026 : à vérifier sur la page de prix du fournisseur. Un modèle absent
de la table donne un coût inconnu (`None`), jamais un coût nul trompeur.
"""

from decimal import Decimal

PRICES_PER_MILLION: dict[str, tuple[Decimal, Decimal]] = {
    "claude-opus-5-6": (Decimal("4"), Decimal("20")),
    "claude-sonnet-5-6": (Decimal("2"), Decimal("10")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "offline-investigator": (Decimal("0"), Decimal("0")),
}


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> Decimal | None:
    """Majorant : les tokens relus depuis le cache sont comptés au plein tarif."""
    prices = PRICES_PER_MILLION.get(model)
    if prices is None:
        return None
    input_price, output_price = prices
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000
