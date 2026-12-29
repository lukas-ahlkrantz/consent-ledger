"""Controlled errors for consent-ledger."""


class LedgerError(Exception):
    """A controlled failure with a process exit code."""

    def __init__(self, message, exit_code=3):
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code


class UsageError(LedgerError):
    def __init__(self, message):
        super().__init__(message, exit_code=2)


class FormatError(LedgerError):
    def __init__(self, message):
        super().__init__(message, exit_code=3)


class IoError(LedgerError):
    def __init__(self, message):
        super().__init__(message, exit_code=3)


class ChainError(LedgerError):
    def __init__(self, message):
        super().__init__(message, exit_code=1)


class CheckError(LedgerError):
    def __init__(self, message):
        super().__init__(message, exit_code=1)
