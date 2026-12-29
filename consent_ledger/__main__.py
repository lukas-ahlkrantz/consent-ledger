"""Allow ``python3 -m consent_ledger``."""

import sys

from consent_ledger.cli import INTERNAL_ERROR_EXIT, INTERNAL_ERROR_MESSAGE, main

try:
    raise SystemExit(main())
except SystemExit:
    raise
except Exception:
    sys.stderr.write(INTERNAL_ERROR_MESSAGE + "\n")
    raise SystemExit(INTERNAL_ERROR_EXIT)

