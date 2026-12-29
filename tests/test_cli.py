"""CLI tests with synthetic data only."""

import io
import json
import os
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_TESTS = Path(__file__).resolve().parent
for _path in (str(_ROOT), str(_TESTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from helpers import PURPOSE, SUBJECT, TERMS, TEST_KEY, TempDir, read_text
from consent_ledger.cli import main


def run_cli(argv, extra_env=None):
    stdout = io.StringIO()
    stderr = io.StringIO()
    old = {}
    if extra_env:
        for key, value in extra_env.items():
            old[key] = os.environ.get(key)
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


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.ledger = self.tmp.join("ledger.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_append_verify_status_text_and_json(self):
        code, out, err = run_cli(["create", self.ledger])
        self.assertEqual(code, 0, err)
        self.assertIn("created", out)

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
                "2026-03-01T12:00:00+01:00",
                "--terms",
                TERMS,
            ]
        )
        self.assertEqual(code, 0, err)

        code, out, err = run_cli(["verify", self.ledger, "--format", "json"])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["count"], 1)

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
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("status: granted", out)

        code, out, err = run_cli(
            [
                "status",
                self.ledger,
                "--subject",
                "subj_demo_99",
                "--purpose",
                PURPOSE,
                "--at",
                "2026-03-01T12:00:00Z",
                "--format",
                "json",
            ]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["status"], "none")
        self.assertFalse(payload["found"])

    def test_broken_chain_exit_code_is_nonzero(self):
        run_cli(["create", self.ledger])
        run_cli(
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
                TERMS,
            ]
        )
        text = read_text(self.ledger).replace("granted", "revoked", 1)
        with open(self.ledger, "w", encoding="utf-8") as handle:
            handle.write(text)
        code, out, err = run_cli(["verify", self.ledger])
        self.assertNotEqual(code, 0)
        self.assertEqual(out, "")
        self.assertIn("broken chain", err)
        self.assertNotIn("Traceback", err)

        code, out, err = run_cli(
            [
                "status",
                self.ledger,
                "--subject",
                SUBJECT,
                "--purpose",
                PURPOSE,
                "--at",
                "2026-03-02T00:00:00Z",
            ]
        )
        self.assertNotEqual(code, 0)

    def test_missing_file_has_no_traceback(self):
        code, out, err = run_cli(["verify", self.tmp.join("missing.jsonl")])
        self.assertNotEqual(code, 0)
        self.assertIn("not found", err)
        self.assertNotIn("Traceback", err)

    def test_naive_query_time_fails(self):
        run_cli(["create", self.ledger])
        code, out, err = run_cli(
            [
                "status",
                self.ledger,
                "--subject",
                SUBJECT,
                "--purpose",
                PURPOSE,
                "--at",
                "2026-03-01T12:00:00",
            ]
        )
        self.assertNotEqual(code, 0)
        self.assertIn("timezone", err)

    def test_keyed_cli_flow_and_key_never_printed(self):
        env_name = "CONSENT_LEDGER_TEST_KEY"
        code, out, err = run_cli(
            ["create", self.ledger, "--keyed", "--key-env", env_name],
            extra_env={env_name: TEST_KEY.decode("ascii")},
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn(TEST_KEY.decode("ascii"), out + err)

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
                TERMS,
                "--key-env",
                env_name,
            ],
            extra_env={env_name: TEST_KEY.decode("ascii")},
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn(TEST_KEY.decode("ascii"), out + err)

        code, out, err = run_cli(["verify", self.ledger])
        self.assertNotEqual(code, 0)
        self.assertIn("requires a key", err)

        code, out, err = run_cli(
            ["verify", self.ledger, "--key-env", env_name, "--require-keyed"],
            extra_env={env_name: TEST_KEY.decode("ascii")},
        )
        self.assertEqual(code, 0, err)

        key_path = self.tmp.join("ledger.key")
        with open(key_path, "wb") as handle:
            handle.write(TEST_KEY + b"\n")
        os.chmod(key_path, 0o600)
        code, out, err = run_cli(["verify", self.ledger, "--key-file", key_path])
        self.assertEqual(code, 0, err)
        self.assertNotIn(TEST_KEY.decode("ascii"), out + err)

        code, out, err = run_cli(
            ["verify", self.ledger, "--key-env", env_name],
            extra_env={env_name: "wrong-synthetic-key"},
        )
        self.assertNotEqual(code, 0)
        self.assertNotIn("wrong-synthetic-key", out + err)
        self.assertNotIn(TEST_KEY.decode("ascii"), out + err)

    def test_cli_rejects_raw_key_argument(self):
        code, out, err = run_cli(["verify", self.ledger, "--key", TEST_KEY.decode("ascii")])
        self.assertNotEqual(code, 0)
        self.assertNotIn(TEST_KEY.decode("ascii"), out)
        self.assertNotIn(TEST_KEY.decode("ascii"), err)
        self.assertIn("must not be passed", err)

    def test_checkpoint_cli_and_extension(self):
        run_cli(["create", self.ledger])
        run_cli(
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
                TERMS,
            ]
        )
        ckpt = self.tmp.join("ledger.ckpt")
        code, out, err = run_cli(["checkpoint", self.ledger, "--output", ckpt])
        self.assertEqual(code, 0, err)
        code, out, err = run_cli(["check", self.ledger, "--checkpoint", ckpt])
        self.assertEqual(code, 0, err)
        self.assertIn("relation: match", out)

        run_cli(
            [
                "append",
                self.ledger,
                "--subject",
                SUBJECT,
                "--purpose",
                PURPOSE,
                "--decision",
                "revoked",
                "--at",
                "2026-03-02T12:00:00Z",
                "--terms",
                TERMS,
            ]
        )
        code, out, err = run_cli(["check", self.ledger, "--checkpoint", ckpt, "--format", "json"])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["relation"], "extended")

        code, out, err = run_cli(["checkpoint", self.ledger, "--output", ckpt])
        self.assertNotEqual(code, 0)
        self.assertIn("already exists", err)

    def test_unkeyed_ledger_rejected_when_key_required(self):
        run_cli(["create", self.ledger])
        env_name = "CONSENT_LEDGER_TEST_KEY"
        code, out, err = run_cli(
            ["verify", self.ledger, "--require-keyed"],
        )
        self.assertNotEqual(code, 0)
        code, out, err = run_cli(
            ["verify", self.ledger, "--key-env", env_name],
            extra_env={env_name: TEST_KEY.decode("ascii")},
        )
        self.assertNotEqual(code, 0)
        self.assertIn("unkeyed", err)
