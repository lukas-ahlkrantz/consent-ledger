"""Safety checks for runtime constraints and output handling."""

import ast
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_TESTS = Path(__file__).resolve().parent
for _path in (str(_ROOT), str(_TESTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from helpers import ROOT
from consent_ledger.textutil import sanitize_text

FORBIDDEN_CALLS = {"eval", "exec", "pickle"}
FORBIDDEN_MODULES = {"subprocess", "pickle"}


class SafetyTests(unittest.TestCase):
    def test_runtime_modules_avoid_forbidden_constructs(self):
        package = ROOT / "consent_ledger"
        for path in sorted(package.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name.split(".")[0], FORBIDDEN_MODULES, path.name)
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        self.assertNotIn(node.module.split(".")[0], FORBIDDEN_MODULES, path.name)
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, FORBIDDEN_CALLS, path.name)

    def test_sanitize_text_escapes_controls(self):
        cleaned = sanitize_text("ok\nline\x1b[31m")
        self.assertNotIn("\n", cleaned)
        self.assertNotIn("\x1b", cleaned)
        self.assertIn("\\u000a", cleaned)
        self.assertIn("\\u001b", cleaned)

    def test_package_imports_from_source_tree(self):
        import consent_ledger

        package_file = Path(consent_ledger.__file__).resolve()
        self.assertTrue(str(package_file).startswith(str(ROOT)))
        self.assertTrue((ROOT / "consent_ledger" / "cli.py").is_file())
        self.assertNotIn("site-packages", str(package_file))
