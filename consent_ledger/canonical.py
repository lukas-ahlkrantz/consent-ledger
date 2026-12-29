"""Strict JSON parsing and canonical serialization."""

import json

from consent_ledger.errors import FormatError
from consent_ledger.limits import MAX_JSON_DEPTH
from consent_ledger.textutil import require_utf8_text


def _reject_constant(value):
    raise FormatError("non-finite numbers are not allowed")


def _reject_float(value):
    raise FormatError("floating-point numbers are not allowed")


def _object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if not isinstance(key, str):
            raise FormatError("object keys must be strings")
        require_utf8_text(key, "JSON object key")
        if key in result:
            raise FormatError("duplicate object key")
        result[key] = value
    return result


def _depth_and_shape(value, depth):
    if depth > MAX_JSON_DEPTH:
        raise FormatError("JSON value is nested too deeply")
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise FormatError("object keys must be strings")
            require_utf8_text(key, "JSON object key")
            _depth_and_shape(child, depth + 1)
        return
    if isinstance(value, list):
        raise FormatError("JSON arrays are not allowed")
    if isinstance(value, bool) or value is None:
        raise FormatError("JSON booleans and null are not allowed")
    if isinstance(value, float):
        raise FormatError("floating-point numbers are not allowed")
    if isinstance(value, int):
        return
    if isinstance(value, str):
        require_utf8_text(value, "JSON string")
        return
    raise FormatError("unsupported JSON value")


def parse_json_object(text):
    if not isinstance(text, str):
        raise FormatError("JSON text must be a string")
    if text == "":
        raise FormatError("empty JSON line")
    try:
        value = json.loads(
            text,
            object_pairs_hook=_object_pairs,
            parse_constant=_reject_constant,
            parse_float=_reject_float,
        )
    except FormatError:
        raise
    except json.JSONDecodeError:
        raise FormatError("invalid JSON")
    except ValueError:
        raise FormatError("invalid JSON")
    if not isinstance(value, dict):
        raise FormatError("JSON value must be an object")
    _depth_and_shape(value, 1)
    return value


def canonical_dumps(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def require_canonical_line(text, parsed):
    if canonical_dumps(parsed) != text:
        raise FormatError("JSON line is not in canonical form")
