"""Safe text handling for identifiers and terminal output."""

import unicodedata

from consent_ledger.errors import FormatError, UsageError
from consent_ledger.limits import MAX_FIELD_CHARS


def is_surrogate(char):
    code = ord(char)
    return 0xD800 <= code <= 0xDFFF


def is_format_or_bidi(char):
    """Return True for invisible format characters and direction controls."""
    if unicodedata.category(char) == "Cf":
        return True
    code = ord(char)
    return code in (
        0x061C,
        0x200E,
        0x200F,
        0x202A,
        0x202B,
        0x202C,
        0x202D,
        0x202E,
        0x2066,
        0x2067,
        0x2068,
        0x2069,
    )


def has_control_chars(value):
    for char in value:
        code = ord(char)
        if code < 32 or code == 127 or 0x80 <= code <= 0x9F:
            return True
        if char in ("\u2028", "\u2029"):
            return True
        if is_surrogate(char) or is_format_or_bidi(char):
            return True
    return False


def require_utf8_text(value, field_name):
    """Reject strings that are not well-formed Unicode text."""
    if not isinstance(value, str):
        raise FormatError("%s must be a string" % field_name)
    for char in value:
        if is_surrogate(char):
            raise FormatError("%s is not valid Unicode text" % field_name)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise FormatError("%s is not valid Unicode text" % field_name)
    return value


def require_nonempty_text(value, field_name):
    """Reject a provided empty string. Missing values stay the caller's concern."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise UsageError("%s must be a string" % field_name)
    if value == "":
        raise UsageError("%s must not be empty" % field_name)
    require_utf8_text(value, field_name)
    return value


def sanitize_text(value):
    """Make control, format, and surrogate characters harmless in text output."""
    if not isinstance(value, str):
        value = str(value)
    parts = []
    for char in value:
        code = ord(char)
        if (
            code < 32
            or code == 127
            or 0x80 <= code <= 0x9F
            or char in ("\u2028", "\u2029")
            or is_surrogate(char)
            or is_format_or_bidi(char)
        ):
            parts.append("\\u%04x" % code)
        else:
            parts.append(char)
    return "".join(parts)


def validate_token(value, field_name):
    if not isinstance(value, str):
        raise FormatError("%s must be a string" % field_name)
    require_utf8_text(value, field_name)
    if value == "":
        raise FormatError("%s must not be empty" % field_name)
    if len(value) > MAX_FIELD_CHARS:
        raise FormatError("%s is too long" % field_name)
    if value != value.strip():
        raise FormatError("%s must not have leading or trailing whitespace" % field_name)
    if has_control_chars(value):
        raise FormatError("%s contains control characters" % field_name)
    if unicodedata.normalize("NFC", value) != value:
        raise FormatError("%s must be Unicode NFC" % field_name)
    return value
