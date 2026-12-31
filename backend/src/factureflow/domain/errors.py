"""Erreurs métier. L'API les traduit en codes HTTP, le domaine ignore ce protocole."""


class DomainError(Exception):
    """Base des erreurs attendues, dont le message peut être montré à l'utilisateur."""


class NotFoundError(DomainError):
    pass


class ConflictError(DomainError):
    """L'état actuel de la ressource interdit l'opération."""


class ForbiddenError(DomainError):
    pass


class InvalidInputError(DomainError):
    pass


class ExtractionError(DomainError):
    """Le document n'a pas pu être lu automatiquement."""
