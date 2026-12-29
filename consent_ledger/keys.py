"""Load an integrity key from the environment or a file. Never echo the key."""

import os

from consent_ledger.errors import FormatError, UsageError
from consent_ledger.fsutil import read_key_bytes
from consent_ledger.limits import MAX_KEY_BYTES, MIN_KEY_BYTES
from consent_ledger.textutil import require_nonempty_text, require_utf8_text


def require_key_bytes(key):
    """Validate a library key. None means unkeyed. Empty is never unkeyed."""
    if key is None:
        return None
    if not isinstance(key, bytes):
        raise UsageError("integrity key must be bytes")
    if len(key) == 0:
        raise UsageError("integrity key is empty")
    if len(key) < MIN_KEY_BYTES:
        raise UsageError("integrity key is too short")
    if len(key) > MAX_KEY_BYTES:
        raise UsageError("integrity key is too long")
    return key


def _normalize_key(raw):
    if raw is None:
        raise UsageError("integrity key is missing")
    if isinstance(raw, str):
        if raw == "":
            raise UsageError("integrity key is empty")
        try:
            require_utf8_text(raw, "integrity key")
            raw = raw.encode("utf-8")
        except (FormatError, UnicodeEncodeError):
            raise UsageError("integrity key is not valid UTF-8")
    if not isinstance(raw, (bytes, bytearray)):
        raise UsageError("integrity key has an invalid type")
    key = bytes(raw)
    if key.endswith(b"\n"):
        key = key[:-1]
        if key.endswith(b"\r"):
            key = key[:-1]
    if len(key) == 0:
        raise UsageError("integrity key is empty")
    return require_key_bytes(key)


def load_key(key_env=None, key_file=None):
    if key_env is not None and key_file is not None:
        raise UsageError("specify only one of --key-env or --key-file")
    if key_env is not None:
        require_nonempty_text(key_env, "key environment variable name")
        if key_env not in os.environ:
            raise UsageError("key environment variable is not set")
        value = os.environ.get(key_env)
        if value is None or value == "":
            raise UsageError("integrity key is empty")
        return _normalize_key(value)
    if key_file is not None:
        require_nonempty_text(key_file, "key file path")
        try:
            raw = read_key_bytes(key_file)
        except Exception:
            raise UsageError("cannot read key file")
        if raw == b"":
            raise UsageError("integrity key is empty")
        return _normalize_key(raw)
    return None
