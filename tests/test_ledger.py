"""Ledger behaviour with synthetic identifiers only."""

import os
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_TESTS = Path(__file__).resolve().parent
for _path in (str(_ROOT), str(_TESTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from helpers import (
    OTHER_KEY,
    PURPOSE,
    SUBJECT,
    TERMS,
    TEST_KEY,
    TempDir,
    read_text,
    rebuild_ledger,
    write_bytes,
)
from consent_ledger.canonical import canonical_dumps, parse_json_object
from consent_ledger.errors import ChainError, CheckError, FormatError, IoError, UsageError
from consent_ledger.ledger import (
    append_event,
    check_checkpoint,
    create_ledger,
    load_ledger,
    make_checkpoint,
    status_at,
    verify_ledger,
    write_checkpoint_file,
)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.ledger = self.tmp.join("ledger.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def _seed(self, key=None):
        create_ledger(self.ledger, keyed=key is not None, key=key)
        append_event(
            self.ledger,
            SUBJECT,
            PURPOSE,
            "granted",
            "2026-03-01T12:00:00+01:00",
            TERMS,
            key=key,
        )
        append_event(
            self.ledger,
            SUBJECT,
            "ads",
            "granted",
            "2026-03-01T13:00:00Z",
            TERMS,
            key=key,
        )
        append_event(
            self.ledger,
            SUBJECT,
            PURPOSE,
            "revoked",
            "2026-03-02T09:00:00+01:00",
            "terms-2026-02",
            key=key,
        )

    def test_create_append_verify(self):
        created = create_ledger(self.ledger)
        self.assertEqual(created["count"], 0)
        self.assertEqual(oct(os.stat(self.ledger).st_mode & 0o777), oct(0o600))
        event = append_event(
            self.ledger,
            SUBJECT,
            PURPOSE,
            "granted",
            "2026-03-01T12:00:00Z",
            TERMS,
        )
        self.assertEqual(event["seq"], 1)
        result = verify_ledger(self.ledger)
        self.assertTrue(result["ok"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["head"], event["hash"])

    def test_create_refuses_existing_file_and_symlink(self):
        create_ledger(self.ledger)
        with self.assertRaises(IoError):
            create_ledger(self.ledger)
        link = self.tmp.join("ledger-link")
        os.symlink(self.ledger, link)
        with self.assertRaises(IoError):
            create_ledger(link)
        empty_dir = self.tmp.join("as-dir")
        os.mkdir(empty_dir)
        with self.assertRaises(IoError):
            create_ledger(empty_dir)

    def test_append_refuses_symlink_and_hardlink(self):
        create_ledger(self.ledger)
        link = self.tmp.join("ledger-link")
        os.symlink(self.ledger, link)
        with self.assertRaises(IoError):
            append_event(link, SUBJECT, PURPOSE, "granted", "2026-03-01T12:00:00Z", TERMS)
        hard = self.tmp.join("ledger-hard")
        os.link(self.ledger, hard)
        with self.assertRaises(IoError):
            append_event(self.ledger, SUBJECT, PURPOSE, "granted", "2026-03-01T12:00:00Z", TERMS)

    def test_append_rejects_earlier_timestamp(self):
        create_ledger(self.ledger)
        append_event(self.ledger, SUBJECT, PURPOSE, "granted", "2026-03-01T12:00:00Z", TERMS)
        with self.assertRaises(FormatError):
            append_event(
                self.ledger,
                SUBJECT,
                PURPOSE,
                "revoked",
                "2026-03-01T11:59:59Z",
                TERMS,
            )
        loaded = load_ledger(self.ledger)
        self.assertEqual(loaded["count"], 1)

    def test_equal_timestamps_are_allowed(self):
        create_ledger(self.ledger)
        append_event(self.ledger, SUBJECT, PURPOSE, "granted", "2026-03-01T12:00:00Z", TERMS)
        append_event(self.ledger, SUBJECT, "ads", "granted", "2026-03-01T12:00:00+00:00", TERMS)
        self.assertEqual(verify_ledger(self.ledger)["count"], 2)

    def test_naive_timestamps_are_rejected(self):
        create_ledger(self.ledger)
        with self.assertRaises(FormatError):
            append_event(self.ledger, SUBJECT, PURPOSE, "granted", "2026-03-01T12:00:00", TERMS)
        append_event(self.ledger, SUBJECT, PURPOSE, "granted", "2026-03-01T12:00:00Z", TERMS)
        with self.assertRaises(FormatError):
            status_at(self.ledger, SUBJECT, PURPOSE, "2026-03-01T12:00:00")

    def test_timezone_offsets_compare_as_instants(self):
        create_ledger(self.ledger)
        append_event(
            self.ledger,
            SUBJECT,
            PURPOSE,
            "granted",
            "2026-03-01T13:00:00+01:00",
            TERMS,
        )
        before = status_at(self.ledger, SUBJECT, PURPOSE, "2026-03-01T11:59:59Z")
        self.assertFalse(before["found"])
        at_event = status_at(self.ledger, SUBJECT, PURPOSE, "2026-03-01T12:00:00Z")
        self.assertEqual(at_event["status"], "granted")
        later_offset = status_at(self.ledger, SUBJECT, PURPOSE, "2026-03-01T07:00:00-05:00")
        self.assertEqual(later_offset["status"], "granted")

    def test_status_uses_latest_event_at_or_before_query(self):
        self._seed()
        none = status_at(self.ledger, SUBJECT, PURPOSE, "2026-03-01T10:00:00Z")
        self.assertEqual(none["status"], "none")
        granted = status_at(self.ledger, SUBJECT, PURPOSE, "2026-03-01T12:30:00+01:00")
        self.assertEqual(granted["status"], "granted")
        revoked = status_at(self.ledger, SUBJECT, PURPOSE, "2026-03-02T09:00:00+01:00")
        self.assertEqual(revoked["status"], "revoked")
        other = status_at(self.ledger, "subj_demo_99", PURPOSE, "2026-03-03T00:00:00Z")
        self.assertEqual(other["status"], "none")

    def _lines(self):
        return read_text(self.ledger).splitlines()

    def _write_lines(self, lines):
        write_bytes(self.ledger, ("\n".join(lines) + "\n").encode("utf-8"))

    def test_modified_event_breaks_chain(self):
        self._seed()
        lines = self._lines()
        event = parse_json_object(lines[1])
        event["decision"] = "revoked"
        lines[1] = canonical_dumps(event)
        self._write_lines(lines)
        with self.assertRaises(ChainError) as ctx:
            verify_ledger(self.ledger)
        self.assertIn("line 2", ctx.exception.message)

    def test_deleted_middle_event_breaks_chain(self):
        self._seed()
        lines = self._lines()
        del lines[2]
        self._write_lines(lines)
        with self.assertRaises(ChainError) as ctx:
            verify_ledger(self.ledger)
        self.assertIn("line 3", ctx.exception.message)

    def test_reordered_events_break_chain(self):
        self._seed()
        lines = self._lines()
        lines[1], lines[2] = lines[2], lines[1]
        self._write_lines(lines)
        with self.assertRaises(ChainError):
            verify_ledger(self.ledger)

    def test_inserted_event_breaks_chain(self):
        self._seed()
        lines = self._lines()
        lines.insert(2, lines[1])
        self._write_lines(lines)
        with self.assertRaises(ChainError):
            verify_ledger(self.ledger)

    def test_backwards_timestamp_breaks_chain_even_if_rehashed(self):
        rebuild_ledger(
            self.ledger,
            [
                {
                    "subject": SUBJECT,
                    "purpose": PURPOSE,
                    "decision": "granted",
                    "at": "2026-03-02T12:00:00Z",
                    "terms": TERMS,
                },
                {
                    "subject": SUBJECT,
                    "purpose": PURPOSE,
                    "decision": "revoked",
                    "at": "2026-03-01T12:00:00Z",
                    "terms": TERMS,
                },
            ],
        )
        with self.assertRaises(ChainError) as ctx:
            verify_ledger(self.ledger)
        self.assertIn("timestamp goes backwards", ctx.exception.message)
        self.assertIn("line 3", ctx.exception.message)

    def test_status_and_append_refuse_broken_chain(self):
        self._seed()
        lines = self._lines()
        event = parse_json_object(lines[2])
        event["purpose"] = "ads-changed"
        lines[2] = canonical_dumps(event)
        self._write_lines(lines)
        with self.assertRaises(ChainError):
            status_at(self.ledger, SUBJECT, PURPOSE, "2026-03-03T00:00:00Z")
        with self.assertRaises(ChainError):
            append_event(
                self.ledger,
                SUBJECT,
                PURPOSE,
                "granted",
                "2026-03-04T00:00:00Z",
                TERMS,
            )

    def test_unparseable_line_is_never_skipped(self):
        self._seed()
        lines = self._lines()
        lines[2] = "{not-json"
        self._write_lines(lines)
        with self.assertRaises(FormatError):
            verify_ledger(self.ledger)
        with self.assertRaises(FormatError):
            status_at(self.ledger, SUBJECT, PURPOSE, "2026-03-03T00:00:00Z")
        with self.assertRaises(FormatError):
            append_event(
                self.ledger,
                SUBJECT,
                PURPOSE,
                "granted",
                "2026-03-04T00:00:00Z",
                TERMS,
            )

    def test_checkpoint_match_extend_truncate_and_rewrite(self):
        self._seed()
        checkpoint = make_checkpoint(self.ledger)
        ckpt_path = self.tmp.join("ledger.ckpt")
        write_checkpoint_file(ckpt_path, checkpoint)
        self.assertEqual(oct(os.stat(ckpt_path).st_mode & 0o777), oct(0o600))

        matched = check_checkpoint(self.ledger, ckpt_path)
        self.assertEqual(matched["relation"], "match")

        append_event(
            self.ledger,
            "subj_demo_02",
            PURPOSE,
            "granted",
            "2026-03-03T00:00:00Z",
            TERMS,
        )
        extended = check_checkpoint(self.ledger, ckpt_path)
        self.assertEqual(extended["relation"], "extended")
        self.assertEqual(extended["count"], 4)
        self.assertEqual(extended["checkpoint_count"], 3)

        lines = self._lines()
        self._write_lines(lines[:-2])
        with self.assertRaises(CheckError) as ctx:
            check_checkpoint(self.ledger, ckpt_path)
        self.assertIn("fewer events", ctx.exception.message)

        rebuild_ledger(
            self.ledger,
            [
                {
                    "subject": "subj_demo_77",
                    "purpose": PURPOSE,
                    "decision": "granted",
                    "at": "2026-03-01T12:00:00+01:00",
                    "terms": TERMS,
                },
                {
                    "subject": "subj_demo_77",
                    "purpose": "ads",
                    "decision": "granted",
                    "at": "2026-03-01T13:00:00Z",
                    "terms": TERMS,
                },
                {
                    "subject": "subj_demo_77",
                    "purpose": PURPOSE,
                    "decision": "revoked",
                    "at": "2026-03-02T09:00:00+01:00",
                    "terms": "terms-2026-02",
                },
            ],
        )
        verify_ledger(self.ledger)
        with self.assertRaises(CheckError) as ctx:
            check_checkpoint(self.ledger, ckpt_path)
        self.assertIn("prefix does not match", ctx.exception.message)

    def test_checkpoint_output_refuses_overwrite(self):
        self._seed()
        checkpoint = make_checkpoint(self.ledger)
        ckpt_path = self.tmp.join("ledger.ckpt")
        write_checkpoint_file(ckpt_path, checkpoint)
        with self.assertRaises(IoError):
            write_checkpoint_file(ckpt_path, checkpoint)
        link = self.tmp.join("ckpt-link")
        os.symlink(ckpt_path, link)
        with self.assertRaises(IoError):
            write_checkpoint_file(link, checkpoint)

    def test_keyed_ledger_requires_correct_key(self):
        self._seed(key=TEST_KEY)
        verify_ledger(self.ledger, key=TEST_KEY)
        with self.assertRaises(CheckError):
            verify_ledger(self.ledger)
        with self.assertRaises(CheckError):
            verify_ledger(self.ledger, key=OTHER_KEY)
        with self.assertRaises(CheckError):
            status_at(self.ledger, SUBJECT, PURPOSE, "2026-03-03T00:00:00Z")
        with self.assertRaises(CheckError):
            append_event(
                self.ledger,
                SUBJECT,
                PURPOSE,
                "granted",
                "2026-03-04T00:00:00Z",
                TERMS,
            )

    def test_key_on_unkeyed_ledger_is_rejected(self):
        self._seed()
        with self.assertRaises(CheckError):
            verify_ledger(self.ledger, key=TEST_KEY)
        with self.assertRaises(CheckError):
            verify_ledger(self.ledger, require_keyed=True)

    def test_require_keyed_accepts_keyed_ledger(self):
        self._seed(key=TEST_KEY)
        result = verify_ledger(self.ledger, key=TEST_KEY, require_keyed=True)
        self.assertTrue(result["keyed"])

    def test_keyed_checkpoint_requires_key(self):
        self._seed(key=TEST_KEY)
        checkpoint = make_checkpoint(self.ledger, key=TEST_KEY)
        ckpt_path = self.tmp.join("ledger.ckpt")
        write_checkpoint_file(ckpt_path, checkpoint)
        check_checkpoint(self.ledger, ckpt_path, key=TEST_KEY)
        with self.assertRaises(CheckError):
            check_checkpoint(self.ledger, ckpt_path)
        with self.assertRaises(CheckError):
            make_checkpoint(self.ledger)

    def test_create_keyed_requires_key(self):
        with self.assertRaises(UsageError):
            create_ledger(self.ledger, keyed=True)

    def test_invalid_utf8_and_controls(self):
        create_ledger(self.ledger)
        write_bytes(self.ledger, b"\xff\xfe not utf-8\n")
        with self.assertRaises(FormatError):
            verify_ledger(self.ledger)
        create_path = self.tmp.join("ledger2.jsonl")
        create_ledger(create_path)
        with self.assertRaises(FormatError):
            append_event(
                create_path,
                "subj_\x01demo",
                PURPOSE,
                "granted",
                "2026-03-01T12:00:00Z",
                TERMS,
            )

    def test_nested_and_oversized_values_are_rejected(self):
        create_ledger(self.ledger)
        nested = '{"alg":"sha256","kind":"header","v":1,"extra":{"a":{"b":1}}}\n'
        write_bytes(self.ledger, nested.encode("utf-8"))
        with self.assertRaises(FormatError):
            verify_ledger(self.ledger)

        create_ledger(self.tmp.join("ok.jsonl"))
        huge = self.tmp.join("huge.jsonl")
        create_ledger(huge)
        with open(huge, "ab") as handle:
            handle.write(b"{" + (b"a" * 5000) + b"}\n")
        with self.assertRaises(FormatError):
            verify_ledger(huge)

    def test_duplicate_keys_are_rejected(self):
        create_ledger(self.ledger)
        write_bytes(
            self.ledger,
            b'{"alg":"sha256","alg":"sha256","kind":"header","v":1}\n',
        )
        with self.assertRaises(FormatError):
            verify_ledger(self.ledger)

    def test_append_does_not_rewrite_existing_bytes(self):
        create_ledger(self.ledger)
        append_event(self.ledger, SUBJECT, PURPOSE, "granted", "2026-03-01T12:00:00Z", TERMS)
        before = read_text(self.ledger)
        append_event(self.ledger, SUBJECT, PURPOSE, "revoked", "2026-03-02T12:00:00Z", TERMS)
        after = read_text(self.ledger)
        self.assertTrue(after.startswith(before))
        self.assertGreater(len(after), len(before))
