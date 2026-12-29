"""Tests for empty values, timestamps, encoding, keys, and identifiers."""

import io
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
_TESTS = Path(__file__).resolve().parent
for _path in (str(_ROOT), str(_TESTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from helpers import PURPOSE, SUBJECT, TERMS, TEST_KEY, TempDir, rebuild_ledger, write_bytes
from consent_ledger.cli import INTERNAL_ERROR_EXIT, main
from consent_ledger.errors import FormatError, UsageError
from consent_ledger.ledger import (
    append_event,
    create_ledger,
    status_at,
    verify_ledger,
)
from consent_ledger.timeutil import parse_timestamp
from consent_ledger.textutil import validate_token


def run_cli(argv, extra_env=None):
    stdout = io.StringIO()
    stderr = io.StringIO()
    old = {}
    if extra_env:
        for key, value in extra_env.items():
            old[key] = os.environ.get(key)
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    try:
        code = main(argv, stdout=stdout, stderr=stderr)
    finally:
        if extra_env:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    return code, stdout.getvalue(), stderr.getvalue()


class HardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.ledger = self.tmp.join("ledger.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_temp_dir_is_created_and_removed(self):
        path = self.tmp.path
        self.assertTrue(path.is_dir())
        marker = self.tmp.join("marker")
        write_bytes(marker, b"x")
        self.assertTrue(os.path.isfile(marker))
        self.tmp.cleanup()
        self.assertFalse(path.exists())
        self.tmp = TempDir()

    def test_empty_key_flags_are_not_treated_as_unkeyed(self):
        create_ledger(self.ledger)
        code, out, err = run_cli(["verify", self.ledger, "--key-file", ""])
        self.assertEqual(code, 2, err)
        self.assertEqual(out, "")
        self.assertNotIn("Traceback", err)

        code, out, err = run_cli(["verify", self.ledger, "--key-env", ""])
        self.assertEqual(code, 2, err)
        self.assertEqual(out, "")

        code, out, err = run_cli(["checkpoint", self.ledger, "--key-file", ""])
        self.assertEqual(code, 2, err)
        code, out, err = run_cli(
            [
                "status",
                self.ledger,
                "--subject",
                SUBJECT,
                "--purpose",
                PURPOSE,
                "--at",
                "2026-03-01T12:00:00Z",
                "--key-env",
                "",
            ]
        )
        self.assertEqual(code, 2, err)

    def test_empty_output_and_paths_are_usage_errors(self):
        create_ledger(self.ledger)
        code, out, err = run_cli(["checkpoint", self.ledger, "--output", ""])
        self.assertEqual(code, 2, err)
        self.assertEqual(out, "")

        code, out, err = run_cli(["create", ""])
        self.assertEqual(code, 2, err)
        self.assertEqual(out, "")

        code, out, err = run_cli(["check", self.ledger, "--checkpoint", ""])
        self.assertEqual(code, 2, err)

        code, out, err = run_cli(
            [
                "append",
                self.ledger,
                "--subject",
                "",
                "--purpose",
                PURPOSE,
                "--decision",
                "granted",
                "--at",
                "2026-03-01T12:00:00Z",
                "--terms",
                TERMS,
            ]
        )
        self.assertEqual(code, 2, err)

        code, out, err = run_cli(
            [
                "append",
                self.ledger,
                "--subject",
                SUBJECT,
                "--purpose",
                "",
                "--decision",
                "granted",
                "--at",
                "2026-03-01T12:00:00Z",
                "--terms",
                TERMS,
            ]
        )
        self.assertEqual(code, 2, err)

        code, out, err = run_cli(
            [
                "append",
                self.ledger,
                "--subject",
                SUBJECT,
                "--purpose",
                PURPOSE,
                "--decision",
                "granted",
                "--at",
                "",
                "--terms",
                TERMS,
            ]
        )
        self.assertEqual(code, 2, err)

        code, out, err = run_cli(
            [
                "append",
                self.ledger,
                "--subject",
                SUBJECT,
                "--purpose",
                PURPOSE,
                "--decision",
                "granted",
                "--at",
                "2026-03-01T12:00:00Z",
                "--terms",
                "",
            ]
        )
        self.assertEqual(code, 2, err)

    def test_empty_environment_key_and_empty_key_file_are_rejected(self):
        create_ledger(self.ledger)
        env_name = "CONSENT_LEDGER_EMPTY_KEY"
        code, out, err = run_cli(
            ["verify", self.ledger, "--key-env", env_name],
            extra_env={env_name: ""},
        )
        self.assertEqual(code, 2, err)
        self.assertEqual(out, "")

        key_path = self.tmp.join("empty.key")
        write_bytes(key_path, b"")
        code, out, err = run_cli(["verify", self.ledger, "--key-file", key_path])
        self.assertEqual(code, 2, err)
        self.assertEqual(out, "")

        write_bytes(key_path, b"\n")
        code, out, err = run_cli(["verify", self.ledger, "--key-file", key_path])
        self.assertEqual(code, 2, err)

    def test_utc_overflow_timestamps_are_rejected_everywhere(self):
        overflow = (
            "0001-01-01T00:00:00+00:01",
            "0001-01-01T00:00:00+14:00",
            "9999-12-31T23:59:59-00:01",
            "9999-12-31T23:59:59-14:00",
        )
        create_ledger(self.ledger)
        for stamp in overflow:
            with self.assertRaises(FormatError):
                parse_timestamp(stamp)
            with self.assertRaises(FormatError):
                append_event(self.ledger, SUBJECT, PURPOSE, "granted", stamp, TERMS)
            with self.assertRaises(FormatError):
                status_at(self.ledger, SUBJECT, PURPOSE, stamp)
            code, out, err = run_cli(
                [
                    "append",
                    self.ledger,
                    "--subject",
                    SUBJECT,
                    "--purpose",
                    PURPOSE,
                    "--decision",
                    "granted",
                    "--at",
                    stamp,
                    "--terms",
                    TERMS,
                ]
            )
            self.assertNotEqual(code, 0, stamp)
            self.assertNotIn("Traceback", err)
            self.assertEqual(out, "")

        parse_timestamp("0001-01-01T00:00:00Z")
        parse_timestamp("9999-12-31T23:59:59.999999Z")
        append_event(self.ledger, SUBJECT, PURPOSE, "granted", "0001-01-01T00:00:00Z", TERMS)
        self.assertTrue(verify_ledger(self.ledger)["ok"])
        result = status_at(self.ledger, SUBJECT, PURPOSE, "0001-01-01T00:00:00Z")
        self.assertEqual(result["status"], "granted")

        rebuild_ledger(
            self.ledger,
            [
                {
                    "subject": SUBJECT,
                    "purpose": PURPOSE,
                    "decision": "granted",
                    "at": "0001-01-01T00:00:00+01:00",
                    "terms": TERMS,
                }
            ],
        )
        with self.assertRaises(FormatError):
            verify_ledger(self.ledger)
        with self.assertRaises(FormatError):
            status_at(self.ledger, SUBJECT, PURPOSE, "2026-03-01T12:00:00Z")
        code, out, err = run_cli(["verify", self.ledger])
        self.assertNotEqual(code, 0)
        self.assertNotIn("Traceback", err)
        self.assertNotIn("OverflowError", err)

    def test_timestamp_requires_ascii_digits_and_full_match(self):
        create_ledger(self.ledger)
        rejected = (
            "2026-03-01T12:00:00Z\n",
            "2026-03-01T12:00:00Z\r",
            "２０２６-03-01T12:00:00Z",
            "2026-03-01T12:00:00Z ",
            " 2026-03-01T12:00:00Z",
            "2026-03-01T12:00:00+0１:00",
        )
        for stamp in rejected:
            with self.assertRaises(FormatError):
                parse_timestamp(stamp)
            with self.assertRaises(FormatError):
                append_event(self.ledger, SUBJECT, PURPOSE, "granted", stamp, TERMS)
            with self.assertRaises(FormatError):
                status_at(self.ledger, SUBJECT, PURPOSE, stamp)

        parse_timestamp("2026-03-01T12:00:00Z")
        parse_timestamp("2026-03-01T12:00:00.123456+01:00")

    def test_invalid_encoding_and_surrogates_are_controlled(self):
        create_ledger(self.ledger)
        bad_path = "ledger-\udcff.jsonl"
        code, out, err = run_cli(["create", bad_path])
        self.assertNotEqual(code, 0)
        self.assertEqual(out, "")
        self.assertNotIn("Traceback", err)

        code, out, err = run_cli(
            [
                "append",
                self.ledger,
                "--subject",
                "subj\udcffdemo",
                "--purpose",
                PURPOSE,
                "--decision",
                "granted",
                "--at",
                "2026-03-01T12:00:00Z",
                "--terms",
                TERMS,
            ]
        )
        self.assertNotEqual(code, 0)
        self.assertNotIn("Traceback", err)

        env_name = "CONSENT_LEDGER_BAD_KEY"
        code, out, err = run_cli(
            ["verify", self.ledger, "--key-env", env_name],
            extra_env={env_name: "synthetic-test-key\udcff"},
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(out, "")
        self.assertNotIn("Traceback", err)
        self.assertNotIn("synthetic-test-key", err)

        with self.assertRaises(FormatError):
            validate_token("subj\ud800demo", "subject")
        with self.assertRaises((FormatError, UsageError)):
            create_ledger(self.tmp.join("bad-\udcff.jsonl"))

        write_bytes(
            self.ledger,
            b'{"alg":"sha256","kind":"header","v":1}\n'
            b'{"alg":"sha256","at":"2026-03-01T12:00:00Z","decision":"granted",'
            b'"hash":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",'
            b'"kind":"event","prev":"0000000000000000000000000000000000000000000000000000000000000000",'
            b'"purpose":"newsletter","seq":1,"subject":"\\ud800","terms":"terms-2026-01","v":1}\n',
        )
        with self.assertRaises(FormatError):
            verify_ledger(self.ledger)
        code, out, err = run_cli(["verify", self.ledger])
        self.assertNotEqual(code, 0)
        self.assertNotIn("Traceback", err)

    def test_invalid_arguments_do_not_repeat_values(self):
        create_ledger(self.ledger)
        secret = "SECRETVALUE-do-not-repeat"
        code, out, err = run_cli(
            [
                "append",
                self.ledger,
                "--subject",
                SUBJECT,
                "--purpose",
                PURPOSE,
                "--decision",
                secret,
                "--at",
                "2026-03-01T12:00:00Z",
                "--terms",
                TERMS,
            ]
        )
        self.assertEqual(code, 2, err)
        self.assertNotIn(secret, out)
        self.assertNotIn(secret, err)
        self.assertNotIn("Traceback", err)

        code, out, err = run_cli(["verify", self.ledger, "--unknown", secret])
        self.assertEqual(code, 2, err)
        self.assertNotIn(secret, out)
        self.assertNotIn(secret, err)

        code, out, err = run_cli(["verify", self.ledger, "--format", secret])
        self.assertEqual(code, 2, err)
        self.assertNotIn(secret, err)

    def test_unexpected_internal_error_has_own_exit_code(self):
        create_ledger(self.ledger)
        with patch("consent_ledger.cli._dispatch", side_effect=RuntimeError("secret-key-material")):
            code, out, err = run_cli(["verify", self.ledger])
        self.assertEqual(code, INTERNAL_ERROR_EXIT)
        self.assertNotEqual(code, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "internal error\n")
        self.assertNotIn("Traceback", err)
        self.assertNotIn("secret-key-material", err)
        self.assertNotIn(self.ledger, err)

    def test_id_fields_reject_format_and_bidi_characters(self):
        create_ledger(self.ledger)
        bad_ids = (
            "subj\u200bdemo",
            "subj\u200cdemo",
            "subj\u200ddemo",
            "subj\u200edemo",
            "subj\u200fdemo",
            "subj\u202ademo",
            "subj\u202edemo",
            "subj\u2066demo",
            "subj\ufeffdemo",
            "subj\u00addemo",
        )
        for value in bad_ids:
            with self.assertRaises(FormatError):
                validate_token(value, "subject")
            with self.assertRaises(FormatError):
                append_event(self.ledger, value, PURPOSE, "granted", "2026-03-01T12:00:00Z", TERMS)
            with self.assertRaises(FormatError):
                append_event(self.ledger, SUBJECT, value, "granted", "2026-03-01T12:00:00Z", TERMS)
            with self.assertRaises(FormatError):
                append_event(self.ledger, SUBJECT, PURPOSE, "granted", "2026-03-01T12:00:00Z", value)
            with self.assertRaises(FormatError):
                status_at(self.ledger, value, PURPOSE, "2026-03-01T12:00:00Z")

        append_event(self.ledger, SUBJECT, PURPOSE, "granted", "2026-03-01T12:00:00Z", TERMS)
        self.assertTrue(verify_ledger(self.ledger)["ok"])

    def test_library_requires_bytes_key_of_valid_length(self):
        create_ledger(self.ledger)
        with self.assertRaises(UsageError) as ctx:
            verify_ledger(self.ledger, key=b"")
        self.assertIn("empty", ctx.exception.message)

        with self.assertRaises(UsageError):
            verify_ledger(self.ledger, key="synthetic-test-key-01")
        with self.assertRaises(UsageError):
            verify_ledger(self.ledger, key=b"short")
        with self.assertRaises(UsageError):
            verify_ledger(self.ledger, key=b"x" * 4097)
        with self.assertRaises(UsageError):
            append_event(
                self.ledger,
                SUBJECT,
                PURPOSE,
                "granted",
                "2026-03-01T12:00:00Z",
                TERMS,
                key=b"",
            )
        with self.assertRaises(UsageError):
            create_ledger(self.tmp.join("keyed.jsonl"), keyed=True, key=b"")
        with self.assertRaises(UsageError):
            create_ledger(self.tmp.join("keyed2.jsonl"), keyed=True, key="synthetic-test-key-01")

        keyed = self.tmp.join("ok-keyed.jsonl")
        create_ledger(keyed, keyed=True, key=TEST_KEY)
        verify_ledger(keyed, key=TEST_KEY)
        with self.assertRaises(UsageError):
            verify_ledger(keyed, key=b"")

        with self.assertRaises(UsageError):
            create_ledger("")
        with self.assertRaises(UsageError):
            verify_ledger("")

    def test_readme_documents_unix_and_checkpoint_output(self):
        readme = (_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Unix-like", readme)
        self.assertIn("fcntl", readme)
        self.assertIn("--output", readme)
        self.assertIn("must be saved to a file with `--output`", readme)
        self.assertIn("| 4 | Unexpected internal error |", readme)
