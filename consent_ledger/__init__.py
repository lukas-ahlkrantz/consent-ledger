"""Append-only consent event ledger."""

from consent_ledger.errors import LedgerError
from consent_ledger.ledger import (
    append_event,
    check_checkpoint,
    create_ledger,
    make_checkpoint,
    status_at,
    verify_ledger,
)

__version__ = "0.1.0"

__all__ = [
    "LedgerError",
    "append_event",
    "check_checkpoint",
    "create_ledger",
    "make_checkpoint",
    "status_at",
    "verify_ledger",
    "__version__",
]
