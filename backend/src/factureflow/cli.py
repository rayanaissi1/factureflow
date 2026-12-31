"""Commandes d'administration : `factureflow --help`."""

import argparse
import logging
import sys
from pathlib import Path

from factureflow.config import get_settings

DEFAULT_DATASET = Path("var/dataset")


def main() -> None:
    if isinstance(sys.stdout, type(sys.__stdout__)):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    arguments = _parser().parse_args()
    arguments.run(arguments)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="factureflow")
    commands = parser.add_subparsers(required=True)

    generate = commands.add_parser("generate", help="Générer des factures fictives")
    generate.add_argument("--count", type=int, default=60)
    generate.add_argument("--seed", type=int, default=42)
    generate.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    generate.set_defaults(run=_generate)

    seed = commands.add_parser("seed", help="Charger le référentiel fictif et les comptes démo")
    seed.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    seed.set_defaults(run=_seed)

    mcp = commands.add_parser("mcp", help="Démarrer le serveur MCP")
    mcp.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    mcp.add_argument("--host", default="127.0.0.1")
    mcp.add_argument("--port", type=int, default=8001)
    mcp.set_defaults(run=_serve_mcp)

    evaluate = commands.add_parser("evaluate", help="Mesurer la qualité sur le jeu de données")
    evaluate.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    evaluate.add_argument("--limit", type=int, help="Taille de l'échantillon équilibré")
    evaluate.add_argument("--output", type=Path, default=Path("var/evaluation"))
    evaluate.set_defaults(run=_evaluate)
    return parser


def _generate(arguments: argparse.Namespace) -> None:
    from factureflow.datagen.dataset import generate_dataset

    manifest = generate_dataset(arguments.dataset, arguments.count, arguments.seed)
    print(f"{len(manifest.items)} factures générées dans {arguments.dataset}")


def _seed(arguments: argparse.Namespace) -> None:
    from factureflow.datagen.dataset import load_manifest
    from factureflow.datagen.seed import seed_reference_data, seed_users
    from factureflow.infra.db.session import build_session_factory, transaction

    settings = get_settings()
    if settings.environment == "production":
        sys.exit("Refusé : les comptes de démonstration n'ont pas leur place en production.")
    cases = [item.case for item in load_manifest(arguments.dataset).items]
    with transaction(build_session_factory(settings.database_url)) as session:
        seed_users(session)
        seed_reference_data(session, cases)
    print("Référentiel fictif et comptes de démonstration chargés.")


def _serve_mcp(arguments: argparse.Namespace) -> None:
    from factureflow.mcp_server import build_server_from_settings

    server = build_server_from_settings(get_settings(), host=arguments.host, port=arguments.port)
    server.run(transport=arguments.transport)


def _evaluate(arguments: argparse.Namespace) -> None:
    from factureflow.evaluation.runner import run_evaluation

    logging.basicConfig(level="WARNING", format="%(message)s")
    logging.getLogger("factureflow").setLevel("INFO")
    report = run_evaluation(get_settings(), arguments.dataset, arguments.limit, arguments.output)
    print(report.to_markdown())


if __name__ == "__main__":
    main()
