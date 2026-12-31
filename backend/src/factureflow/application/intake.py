"""Réception d'un document et mise en file de traitement."""

import hashlib
import logging
from datetime import timedelta
from pathlib import PurePath

from sqlalchemy.exc import IntegrityError

from factureflow.application.ports import DocumentStorage, ProcessingQueue
from factureflow.domain.errors import ConflictError, InvalidInputError
from factureflow.infra.db.invoices import InvoiceRepository
from factureflow.infra.db.session import SessionFactory, transaction
from factureflow.infra.db.tables import InvoiceRow

logger = logging.getLogger(__name__)

PENDING_GRACE = timedelta(minutes=2)

# Signature des fichiers acceptés : (premiers octets, type MIME, extension).
_SIGNATURES = (
    (b"%PDF-", "application/pdf", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
)


class InvoiceIntake:
    def __init__(
        self,
        sessions: SessionFactory,
        storage: DocumentStorage,
        queue: ProcessingQueue,
        max_bytes: int,
        stale_after: timedelta,
    ) -> None:
        self._sessions = sessions
        self._storage = storage
        self._queue = queue
        self._max_bytes = max_bytes
        self._stale_after = stale_after

    def receive(self, content: bytes, filename: str, username: str) -> InvoiceRow:
        if len(content) > self._max_bytes:
            raise InvalidInputError(f"Fichier trop lourd : {self._max_bytes // 2**20} Mo maximum.")
        content_type, extension = detect_type(content)
        digest = hashlib.sha256(content).hexdigest()

        key = self._storage.save(content, extension)
        try:
            with transaction(self._sessions) as session:
                repository = InvoiceRepository(session)
                if repository.find_by_hash(digest):
                    raise ConflictError("Ce fichier a déjà été envoyé.")
                row = InvoiceRow(
                    filename=PurePath(filename.replace("\\", "/")).name[:255]
                    or f"facture.{extension}",
                    content_type=content_type,
                    storage_key=key,
                    sha256=digest,
                    uploaded_by=username,
                )
                repository.add(row)
                repository.record(row.id, username, "UPLOADED", filename=row.filename)
        except IntegrityError as error:  # Même fichier envoyé deux fois au même instant.
            self._storage.delete(key)
            raise ConflictError("Ce fichier a déjà été envoyé.") from error
        except Exception:
            self._storage.delete(key)
            raise
        self.submit(row.id)
        return row

    def submit(self, invoice_id: str) -> None:
        """Une file indisponible ne perd rien : `requeue_stuck` reprendra la facture."""
        try:
            self._queue.enqueue(invoice_id)
        except Exception:
            logger.exception("Mise en file impossible pour la facture %s", invoice_id)

    def requeue_stuck(self) -> int:
        with self._sessions() as session:
            ids = InvoiceRepository(session).stuck_ids(PENDING_GRACE, self._stale_after)
        for invoice_id in ids:
            self.submit(invoice_id)
        return len(ids)


def detect_type(content: bytes) -> tuple[str, str]:
    """Se fie au contenu, pas à l'extension ni au type annoncés par le navigateur."""
    for signature, content_type, extension in _SIGNATURES:
        if content.startswith(signature):
            return content_type, extension
    raise InvalidInputError("Format non pris en charge : envoyez un PDF, un PNG ou un JPEG.")
