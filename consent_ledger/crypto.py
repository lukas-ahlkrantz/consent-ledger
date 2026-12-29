"""Hashing helpers. Keys never appear in errors or output."""

import hashlib
import hmac

from consent_ledger.errors import FormatError
from consent_ledger.limits import ALG_HMAC, ALG_SHA256


def digest_bytes(alg, payload, key):
    if not isinstance(payload, bytes):
        raise FormatError("hash payload must be bytes")
    if alg == ALG_SHA256:
        if key is not None:
            raise FormatError("unkeyed digest cannot use a key")
        return hashlib.sha256(payload).hexdigest()
    if alg == ALG_HMAC:
        if key is None:
            raise FormatError("keyed digest requires a key")
        return hmac.new(key, payload, hashlib.sha256).hexdigest()
    raise FormatError("unsupported algorithm")


def digests_equal(left, right):
    if not isinstance(left, str) or not isinstance(right, str):
        return False
    if len(left) != 64 or len(right) != 64:
        return False
    try:
        left_bytes = bytes.fromhex(left)
        right_bytes = bytes.fromhex(right)
    except ValueError:
        return False
    return hmac.compare_digest(left_bytes, right_bytes)


def is_hex_digest(value):
    if not isinstance(value, str) or len(value) != 64:
        return False
    for char in value:
        if char not in "0123456789abcdef":
            return False
    return True
