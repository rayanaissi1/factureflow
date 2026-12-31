"""Écriture et lecture d'un jeu de données : documents et vérité terrain."""

import random
from pathlib import Path

from pydantic import BaseModel

from factureflow.datagen.render import render_pdf, simulate_scan
from factureflow.datagen.scenarios import Case, build_cases

MANIFEST = "manifest.json"
SCAN_RATIO = 0.3


class DatasetItem(BaseModel):
    file: str
    is_scan: bool
    case: Case


class Manifest(BaseModel):
    seed: int
    items: list[DatasetItem]


def generate_dataset(directory: Path, count: int, seed: int = 42) -> Manifest:
    """Même graine, mêmes factures : les évaluations restent comparables dans le temps."""
    directory.mkdir(parents=True, exist_ok=True)
    items = []
    for case in build_cases(count, seed):
        rng = random.Random(f"{seed}-{case.id}")
        content = render_pdf(case.truth, rng)
        is_scan = rng.random() < SCAN_RATIO
        if is_scan:
            content = simulate_scan(content, rng)
        name = f"{case.id}.{'jpg' if is_scan else 'pdf'}"
        (directory / name).write_bytes(content)
        items.append(DatasetItem(file=name, is_scan=is_scan, case=case))
    manifest = Manifest(seed=seed, items=items)
    (directory / MANIFEST).write_text(manifest.model_dump_json(indent=1), encoding="utf-8")
    return manifest


def load_manifest(directory: Path) -> Manifest:
    return Manifest.model_validate_json((directory / MANIFEST).read_text(encoding="utf-8"))
