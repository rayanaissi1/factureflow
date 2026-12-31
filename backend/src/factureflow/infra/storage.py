"""Stockage des documents sur disque. Un stockage S3 ou GCS implémenterait la même interface."""

import re
from pathlib import Path
from uuid import uuid4

_KEY = re.compile(r"[0-9a-f]{32}\.(?:pdf|png|jpg)")


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self._root = root

    def save(self, content: bytes, extension: str) -> str:
        """Le nom vient du serveur, jamais de l'utilisateur."""
        key = f"{uuid4().hex}.{extension}"
        self._root.mkdir(parents=True, exist_ok=True)
        self._path(key).write_bytes(content)
        return key

    def load(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def _path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            raise ValueError("Clé de stockage invalide.")
        return self._root / key
