"""Shared helpers for synthetic ledger tests."""

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from consent_ledger.canonical import canonical_dumps
from consent_ledger.crypto import digest_bytes
from consent_ledger.ledger import _event_hash_payload, _header_line
from consent_ledger.limits import ALG_HMAC, ALG_SHA256, GENESIS_HASH

TEST_KEY = b"synthetic-test-key-01"
OTHER_KEY = b"synthetic-test-key-02"
SUBJECT = "subj_demo_01"
PURPOSE = "newsletter"
TERMS = "terms-2026-01"


class TempDir(object):
    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="consent-ledger-test-")
        self.path = Path(self._tmp.name)

    def cleanup(self):
        self._tmp.cleanup()

    def join(self, name):
        return str(self.path / name)


def write_bytes(path, data):
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, 0o600)


def read_text(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def rebuild_ledger(path, events, key=None):
    alg = ALG_HMAC if key is not None else ALG_SHA256
    lines = [_header_line(alg, key).rstrip("\n")]
    prev = GENESIS_HASH
    seq = 1
    for item in events:
        event = {
            "alg": alg,
            "at": item["at"],
            "decision": item["decision"],
            "kind": "event",
            "prev": prev,
            "purpose": item["purpose"],
            "seq": seq,
            "subject": item["subject"],
            "terms": item["terms"],
            "v": 1,
        }
        event["hash"] = digest_bytes(alg, _event_hash_payload(event), key)
        lines.append(canonical_dumps(event))
        prev = event["hash"]
        seq += 1
    write_bytes(path, ("\n".join(lines) + "\n").encode("utf-8"))
    return lines
