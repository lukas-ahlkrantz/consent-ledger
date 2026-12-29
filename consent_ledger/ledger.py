"""Create, append, verify, query, and checkpoint a consent ledger."""

import os

from consent_ledger.canonical import canonical_dumps, parse_json_object, require_canonical_line
from consent_ledger.crypto import digest_bytes, digests_equal, is_hex_digest
from consent_ledger.errors import ChainError, CheckError, FormatError, IoError, UsageError
from consent_ledger.fsutil import (
    append_bytes,
    create_exclusive_file,
    open_ledger_for_append,
    read_checkpoint_bytes,
    read_fd_bytes,
    read_ledger_bytes,
    require_path,
)
from consent_ledger.keys import require_key_bytes
from consent_ledger.limits import (
    ALG_HMAC,
    ALG_SHA256,
    DECISIONS,
    FORMAT_VERSION,
    GENESIS_HASH,
    MAX_EVENTS,
    MAX_FILE_BYTES,
    MAX_LINE_BYTES,
)
from consent_ledger.textutil import validate_token
from consent_ledger.timeutil import compare_instants, parse_timestamp

HEADER_KEYS_UNKEYED = ("alg", "kind", "v")
HEADER_KEYS_KEYED = ("alg", "kind", "mac", "v")
EVENT_KEYS = (
    "alg",
    "at",
    "decision",
    "hash",
    "kind",
    "prev",
    "purpose",
    "seq",
    "subject",
    "terms",
    "v",
)
CHECKPOINT_KEYS = ("alg", "count", "digest", "head", "kind", "v")


def _decode_utf8(data, what):
    if data.startswith(b"\xef\xbb\xbf"):
        raise FormatError("%s must not start with a UTF-8 BOM" % what)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise FormatError("%s is not valid UTF-8" % what)


def _split_lines(text, what):
    if text == "":
        raise FormatError("%s is empty" % what)
    if "\r" in text:
        raise FormatError("%s must use LF line endings" % what)
    if not text.endswith("\n"):
        raise FormatError("%s must end with a newline" % what)
    lines = text.split("\n")
    if lines[-1] != "":
        raise FormatError("%s must end with a newline" % what)
    lines = lines[:-1]
    if not lines:
        raise FormatError("%s is empty" % what)
    for index, line in enumerate(lines, start=1):
        encoded = line.encode("utf-8")
        if len(encoded) > MAX_LINE_BYTES:
            raise FormatError("%s line %d is too large" % (what, index))
        if line == "":
            raise FormatError("%s line %d is empty" % (what, index))
    return lines


def _require_keys(obj, expected, line_no):
    actual = tuple(sorted(obj.keys()))
    wanted = tuple(sorted(expected))
    if actual != wanted:
        raise FormatError("line %d has an unexpected field set" % line_no)


def _require_version(obj, line_no):
    version = obj.get("v")
    if isinstance(version, bool) or not isinstance(version, int) or version != FORMAT_VERSION:
        raise FormatError("line %d has an unsupported format version" % line_no)


def _header_mac_payload(alg):
    return canonical_dumps({"alg": alg, "kind": "header", "v": FORMAT_VERSION}).encode("utf-8")


def _event_hash_payload(event):
    body = {
        "alg": event["alg"],
        "at": event["at"],
        "decision": event["decision"],
        "kind": event["kind"],
        "prev": event["prev"],
        "purpose": event["purpose"],
        "seq": event["seq"],
        "subject": event["subject"],
        "terms": event["terms"],
        "v": event["v"],
    }
    return canonical_dumps(body).encode("utf-8")


def _checkpoint_digest_payload(checkpoint):
    body = {
        "alg": checkpoint["alg"],
        "count": checkpoint["count"],
        "head": checkpoint["head"],
        "kind": checkpoint["kind"],
        "v": checkpoint["v"],
    }
    return canonical_dumps(body).encode("utf-8")


def _parse_header(line, key, require_keyed):
    parsed = parse_json_object(line)
    require_canonical_line(line, parsed)
    _require_version(parsed, 1)
    if parsed.get("kind") != "header":
        raise FormatError("line 1 must be a header")
    alg = parsed.get("alg")
    if alg not in (ALG_SHA256, ALG_HMAC):
        raise FormatError("line 1 has an unsupported algorithm")

    keyed = alg == ALG_HMAC
    if keyed:
        _require_keys(parsed, HEADER_KEYS_KEYED, 1)
        mac = parsed.get("mac")
        if not is_hex_digest(mac):
            raise FormatError("line 1 has an invalid MAC")
    else:
        _require_keys(parsed, HEADER_KEYS_UNKEYED, 1)

    if require_keyed and not keyed:
        raise CheckError("keyed verification was required but the ledger is unkeyed")
    if keyed and key is None:
        raise CheckError("ledger is keyed and requires a key")
    if (not keyed) and key is not None:
        raise CheckError("a key was provided but the ledger is unkeyed")
    if keyed:
        expected = digest_bytes(ALG_HMAC, _header_mac_payload(alg), key)
        if not digests_equal(mac, expected):
            raise CheckError("ledger MAC does not match the provided key")
    return alg, keyed


def _parse_event(line, line_no, expected_seq, expected_prev, expected_alg, last_instant, key):
    try:
        parsed = parse_json_object(line)
        require_canonical_line(line, parsed)
        _require_version(parsed, line_no)
        _require_keys(parsed, EVENT_KEYS, line_no)
        if parsed.get("kind") != "event":
            raise FormatError("line %d is not an event" % line_no)
        if parsed.get("alg") != expected_alg:
            raise ChainError("broken chain at line %d: algorithm mismatch" % line_no)

        seq = parsed.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int):
            raise FormatError("line %d: seq must be an integer" % line_no)
        if seq != expected_seq:
            raise ChainError("broken chain at line %d: unexpected sequence number" % line_no)

        subject = validate_token(parsed.get("subject"), "subject")
        purpose = validate_token(parsed.get("purpose"), "purpose")
        terms = validate_token(parsed.get("terms"), "terms")
        decision = parsed.get("decision")
        if decision not in DECISIONS:
            raise FormatError("line %d: decision must be granted or revoked" % line_no)

        at_text = parsed.get("at")
        instant = parse_timestamp(at_text, "line %d timestamp" % line_no)

        prev = parsed.get("prev")
        digest = parsed.get("hash")
        if not is_hex_digest(prev) or not is_hex_digest(digest):
            raise FormatError("line %d has an invalid hash field" % line_no)
        if prev != expected_prev:
            raise ChainError("broken chain at line %d: previous-hash mismatch" % line_no)

        expected_hash = digest_bytes(expected_alg, _event_hash_payload(parsed), key)
        if not digests_equal(digest, expected_hash):
            raise ChainError("broken chain at line %d: event hash mismatch" % line_no)

        if last_instant is not None and compare_instants(instant, last_instant) < 0:
            raise ChainError("broken chain at line %d: timestamp goes backwards" % line_no)
    except FormatError as exc:
        if exc.message.startswith("line "):
            raise
        raise FormatError("line %d: %s" % (line_no, exc.message))

    event = {
        "alg": expected_alg,
        "at": at_text,
        "decision": decision,
        "hash": digest,
        "instant": instant,
        "kind": "event",
        "line": line_no,
        "prev": prev,
        "purpose": purpose,
        "seq": seq,
        "subject": subject,
        "terms": terms,
        "v": FORMAT_VERSION,
    }
    return event


def _load_ledger_text(text, key, require_keyed):
    lines = _split_lines(text, "ledger")
    alg, keyed = _parse_header(lines[0], key, require_keyed)
    events = []
    prev = GENESIS_HASH
    last_instant = None
    if len(lines) - 1 > MAX_EVENTS:
        raise FormatError("ledger has too many events")
    for offset, line in enumerate(lines[1:], start=1):
        event = _parse_event(
            line,
            offset + 1,
            offset,
            prev,
            alg,
            last_instant,
            key,
        )
        events.append(event)
        prev = event["hash"]
        last_instant = event["instant"]
    return {
        "alg": alg,
        "count": len(events),
        "events": events,
        "head": prev,
        "keyed": keyed,
    }


def load_ledger(path, key=None, require_keyed=False):
    require_path(path, "ledger path")
    key = require_key_bytes(key)
    data = read_ledger_bytes(path)
    text = _decode_utf8(data, "ledger")
    return _load_ledger_text(text, key, require_keyed)


def _header_line(alg, key):
    if alg == ALG_SHA256:
        header = {"alg": alg, "kind": "header", "v": FORMAT_VERSION}
        return canonical_dumps(header) + "\n"
    header = {
        "alg": alg,
        "kind": "header",
        "mac": digest_bytes(ALG_HMAC, _header_mac_payload(alg), key),
        "v": FORMAT_VERSION,
    }
    return canonical_dumps(header) + "\n"


def create_ledger(path, keyed=False, key=None):
    require_path(path, "ledger path")
    key = require_key_bytes(key)
    if keyed:
        if key is None:
            raise UsageError("creating a keyed ledger requires a key")
        alg = ALG_HMAC
    else:
        if key is not None:
            raise UsageError("creating an unkeyed ledger must not use a key")
        alg = ALG_SHA256
    payload = _header_line(alg, key).encode("utf-8")
    create_exclusive_file(path, payload)
    return {"alg": alg, "count": 0, "head": GENESIS_HASH, "keyed": keyed}


def _build_event(alg, seq, prev, subject, purpose, decision, at_text, terms, key):
    event = {
        "alg": alg,
        "at": at_text,
        "decision": decision,
        "kind": "event",
        "prev": prev,
        "purpose": purpose,
        "seq": seq,
        "subject": subject,
        "terms": terms,
        "v": FORMAT_VERSION,
    }
    event["hash"] = digest_bytes(alg, _event_hash_payload(event), key)
    return event


def append_event(path, subject, purpose, decision, at, terms, key=None):
    require_path(path, "ledger path")
    key = require_key_bytes(key)
    subject = validate_token(subject, "subject")
    purpose = validate_token(purpose, "purpose")
    terms = validate_token(terms, "terms")
    if not isinstance(decision, str) or decision == "":
        raise FormatError("decision must be granted or revoked")
    if decision not in DECISIONS:
        raise FormatError("decision must be granted or revoked")
    instant = parse_timestamp(at, "timestamp")

    fd = open_ledger_for_append(path)
    try:
        data = read_fd_bytes(fd, MAX_FILE_BYTES, path)
        text = _decode_utf8(data, "ledger")
        loaded = _load_ledger_text(text, key, require_keyed=False)
        if loaded["count"] >= MAX_EVENTS:
            raise FormatError("ledger has too many events")
        if loaded["events"]:
            last = loaded["events"][-1]
            if compare_instants(instant, last["instant"]) < 0:
                raise FormatError("timestamp is earlier than the latest event")
        event = _build_event(
            loaded["alg"],
            loaded["count"] + 1,
            loaded["head"],
            subject,
            purpose,
            decision,
            at,
            terms,
            key,
        )
        line = canonical_dumps(
            {
                "alg": event["alg"],
                "at": event["at"],
                "decision": event["decision"],
                "hash": event["hash"],
                "kind": event["kind"],
                "prev": event["prev"],
                "purpose": event["purpose"],
                "seq": event["seq"],
                "subject": event["subject"],
                "terms": event["terms"],
                "v": event["v"],
            }
        )
        encoded = (line + "\n").encode("utf-8")
        if len(data) + len(encoded) > MAX_FILE_BYTES:
            raise FormatError("ledger would become too large")
        append_bytes(fd, encoded, path)
        return event
    finally:
        os.close(fd)


def verify_ledger(path, key=None, require_keyed=False):
    require_path(path, "ledger path")
    key = require_key_bytes(key)
    loaded = load_ledger(path, key=key, require_keyed=require_keyed)
    return {
        "alg": loaded["alg"],
        "count": loaded["count"],
        "head": loaded["head"],
        "keyed": loaded["keyed"],
        "ok": True,
    }


def status_at(path, subject, purpose, at, key=None, require_keyed=False):
    require_path(path, "ledger path")
    key = require_key_bytes(key)
    subject = validate_token(subject, "subject")
    purpose = validate_token(purpose, "purpose")
    query_instant = parse_timestamp(at, "timestamp")
    loaded = load_ledger(path, key=key, require_keyed=require_keyed)

    chosen = None
    for event in loaded["events"]:
        if event["subject"] != subject or event["purpose"] != purpose:
            continue
        if compare_instants(event["instant"], query_instant) <= 0:
            chosen = event

    if chosen is None:
        return {
            "at": at,
            "decision": None,
            "event_at": None,
            "found": False,
            "purpose": purpose,
            "seq": None,
            "status": "none",
            "subject": subject,
            "terms": None,
        }
    return {
        "at": at,
        "decision": chosen["decision"],
        "event_at": chosen["at"],
        "found": True,
        "purpose": purpose,
        "seq": chosen["seq"],
        "status": chosen["decision"],
        "subject": subject,
        "terms": chosen["terms"],
    }


def make_checkpoint(path, key=None, require_keyed=False):
    require_path(path, "ledger path")
    key = require_key_bytes(key)
    loaded = load_ledger(path, key=key, require_keyed=require_keyed)
    checkpoint = {
        "alg": loaded["alg"],
        "count": loaded["count"],
        "head": loaded["head"],
        "kind": "checkpoint",
        "v": FORMAT_VERSION,
    }
    checkpoint["digest"] = digest_bytes(
        loaded["alg"],
        _checkpoint_digest_payload(checkpoint),
        key if loaded["keyed"] else None,
    )
    return checkpoint


def parse_checkpoint_text(text, key=None, require_keyed=False):
    key = require_key_bytes(key)
    lines = _split_lines(text, "checkpoint")
    if len(lines) != 1:
        raise FormatError("checkpoint must contain exactly one line")
    parsed = parse_json_object(lines[0])
    require_canonical_line(lines[0], parsed)
    _require_version(parsed, 1)
    _require_keys(parsed, CHECKPOINT_KEYS, 1)
    if parsed.get("kind") != "checkpoint":
        raise FormatError("checkpoint kind is invalid")
    alg = parsed.get("alg")
    if alg not in (ALG_SHA256, ALG_HMAC):
        raise FormatError("checkpoint has an unsupported algorithm")
    count = parsed.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 0 or count > MAX_EVENTS:
        raise FormatError("checkpoint count is invalid")
    head = parsed.get("head")
    digest = parsed.get("digest")
    if not is_hex_digest(head) or not is_hex_digest(digest):
        raise FormatError("checkpoint has an invalid hash field")

    keyed = alg == ALG_HMAC
    if require_keyed and not keyed:
        raise CheckError("keyed verification was required but the checkpoint is unkeyed")
    if keyed and key is None:
        raise CheckError("checkpoint is keyed and requires a key")
    if (not keyed) and key is not None:
        raise CheckError("a key was provided but the checkpoint is unkeyed")

    expected = digest_bytes(alg, _checkpoint_digest_payload(parsed), key if keyed else None)
    if not digests_equal(digest, expected):
        raise CheckError("checkpoint digest does not match")
    return {
        "alg": alg,
        "count": count,
        "digest": digest,
        "head": head,
        "keyed": keyed,
    }


def load_checkpoint(path, key=None, require_keyed=False):
    require_path(path, "checkpoint path")
    key = require_key_bytes(key)
    data = read_checkpoint_bytes(path)
    text = _decode_utf8(data, "checkpoint")
    return parse_checkpoint_text(text, key=key, require_keyed=require_keyed)


def write_checkpoint_file(path, checkpoint):
    require_path(path, "checkpoint path")
    line = canonical_dumps(
        {
            "alg": checkpoint["alg"],
            "count": checkpoint["count"],
            "digest": checkpoint["digest"],
            "head": checkpoint["head"],
            "kind": "checkpoint",
            "v": FORMAT_VERSION,
        }
    )
    create_exclusive_file(path, (line + "\n").encode("utf-8"))


def check_checkpoint(path, checkpoint_path, key=None, require_keyed=False):
    require_path(path, "ledger path")
    require_path(checkpoint_path, "checkpoint path")
    key = require_key_bytes(key)
    loaded = load_ledger(path, key=key, require_keyed=require_keyed)
    checkpoint = load_checkpoint(checkpoint_path, key=key, require_keyed=require_keyed)

    if loaded["alg"] != checkpoint["alg"]:
        raise CheckError("checkpoint algorithm does not match the ledger")

    if loaded["count"] < checkpoint["count"]:
        raise CheckError(
            "checkpoint mismatch: ledger has fewer events than the checkpoint"
        )

    if checkpoint["count"] == 0:
        prefix_head = GENESIS_HASH
    else:
        prefix_head = loaded["events"][checkpoint["count"] - 1]["hash"]

    if prefix_head != checkpoint["head"]:
        raise CheckError("checkpoint mismatch: ledger prefix does not match the checkpoint")

    if loaded["count"] == checkpoint["count"]:
        relation = "match"
    else:
        relation = "extended"

    return {
        "alg": loaded["alg"],
        "checkpoint_count": checkpoint["count"],
        "checkpoint_head": checkpoint["head"],
        "count": loaded["count"],
        "head": loaded["head"],
        "keyed": loaded["keyed"],
        "ok": True,
        "relation": relation,
    }
