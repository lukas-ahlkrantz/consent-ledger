"""Command-line interface for consent-ledger."""

import argparse
import json
import sys

from consent_ledger import __version__
from consent_ledger.errors import LedgerError, UsageError
from consent_ledger.keys import load_key
from consent_ledger.ledger import (
    append_event,
    check_checkpoint,
    create_ledger,
    make_checkpoint,
    status_at,
    verify_ledger,
    write_checkpoint_file,
)
from consent_ledger.textutil import require_nonempty_text, sanitize_text

INTERNAL_ERROR_EXIT = 4
INTERNAL_ERROR_MESSAGE = "internal error"

_NONEMPTY_FIELDS = (
    ("ledger", "ledger path"),
    ("subject", "--subject"),
    ("purpose", "--purpose"),
    ("decision", "--decision"),
    ("at", "--at"),
    ("terms", "--terms"),
    ("key_env", "--key-env"),
    ("key_file", "--key-file"),
    ("output", "--output"),
    ("checkpoint", "--checkpoint"),
    ("format", "--format"),
)


class _SafeArgumentParser(argparse.ArgumentParser):
    """Argument parser that never repeats argument values in errors."""

    def error(self, message):
        self.exit(2, "%s: invalid or unknown arguments\n" % self.prog)


def _add_key_args(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--key-env",
        metavar="NAME",
        help="read the integrity key from environment variable NAME",
    )
    group.add_argument(
        "--key-file",
        metavar="PATH",
        help="read the integrity key from PATH",
    )
    parser.add_argument(
        "--require-keyed",
        action="store_true",
        help="reject a ledger that is not keyed",
    )


def _add_format_arg(parser):
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="output format (default: text)",
    )


def build_parser():
    parser = _SafeArgumentParser(
        prog="consent-ledger",
        description=(
            "Create and inspect an append-only consent event ledger. "
            "Offline, standard library only."
        ),
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version="consent-ledger " + __version__)
    sub = parser.add_subparsers(dest="command")

    create = sub.add_parser("create", help="create a new empty ledger", allow_abbrev=False)
    create.add_argument("ledger", help="path of the ledger to create")
    create.add_argument(
        "--keyed",
        action="store_true",
        help="create a keyed ledger; requires --key-env or --key-file",
    )
    key_group = create.add_mutually_exclusive_group()
    key_group.add_argument("--key-env", metavar="NAME", help="read the integrity key from NAME")
    key_group.add_argument("--key-file", metavar="PATH", help="read the integrity key from PATH")
    _add_format_arg(create)

    append = sub.add_parser("append", help="append one event to the end of a ledger", allow_abbrev=False)
    append.add_argument("ledger", help="path of the ledger")
    append.add_argument("--subject", required=True, help="pseudonymous subject id")
    append.add_argument("--purpose", required=True, help="purpose identifier")
    append.add_argument(
        "--decision",
        required=True,
        choices=("granted", "revoked"),
        help="granted or revoked",
    )
    append.add_argument("--at", required=True, help="timezone-aware timestamp")
    append.add_argument("--terms", required=True, help="terms version")
    key_group = append.add_mutually_exclusive_group()
    key_group.add_argument("--key-env", metavar="NAME", help="read the integrity key from NAME")
    key_group.add_argument("--key-file", metavar="PATH", help="read the integrity key from PATH")
    _add_format_arg(append)

    verify = sub.add_parser("verify", help="verify the whole chain", allow_abbrev=False)
    verify.add_argument("ledger", help="path of the ledger")
    _add_key_args(verify)
    _add_format_arg(verify)

    status = sub.add_parser(
        "status",
        help="show status for a subject and purpose at a time",
        allow_abbrev=False,
    )
    status.add_argument("ledger", help="path of the ledger")
    status.add_argument("--subject", required=True, help="pseudonymous subject id")
    status.add_argument("--purpose", required=True, help="purpose identifier")
    status.add_argument("--at", required=True, help="timezone-aware query timestamp")
    _add_key_args(status)
    _add_format_arg(status)

    checkpoint = sub.add_parser(
        "checkpoint",
        help="compute a checkpoint of the current ledger",
        allow_abbrev=False,
    )
    checkpoint.add_argument("ledger", help="path of the ledger")
    checkpoint.add_argument(
        "--output",
        metavar="PATH",
        help="write the checkpoint to a new file; refuses to overwrite",
    )
    _add_key_args(checkpoint)
    _add_format_arg(checkpoint)

    check = sub.add_parser(
        "check",
        help="compare a ledger with a stored checkpoint",
        allow_abbrev=False,
    )
    check.add_argument("ledger", help="path of the ledger")
    check.add_argument("--checkpoint", required=True, metavar="PATH", help="checkpoint file")
    _add_key_args(check)
    _add_format_arg(check)

    return parser


def _emit(fmt, payload, text_lines, stdout):
    if fmt == "json":
        stdout.write(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True))
        stdout.write("\n")
        return
    for line in text_lines:
        stdout.write(sanitize_text(line) + "\n")


def _key_from_args(args):
    return load_key(getattr(args, "key_env", None), getattr(args, "key_file", None))


def _reject_raw_key_argument(argv):
    for item in argv:
        if item == "--key" or (isinstance(item, str) and item.startswith("--key=")):
            raise UsageError("the integrity key must not be passed as a command-line argument")


def _reject_empty_provided_values(args):
    for attr, label in _NONEMPTY_FIELDS:
        if not hasattr(args, attr):
            continue
        value = getattr(args, attr)
        if value is None:
            continue
        require_nonempty_text(value, label)


def _parse_args(parser, argv, stdout, stderr):
    old_stdout = sys.stdout
    old_stderr = sys.stderr
    sys.stdout = stdout
    sys.stderr = stderr
    try:
        return parser.parse_args(argv)
    finally:
        sys.stdout = old_stdout
        sys.stderr = old_stderr


def main(argv=None, stdout=None, stderr=None):
    if stdout is None:
        stdout = sys.stdout
    if stderr is None:
        stderr = sys.stderr
    if argv is None:
        argv = sys.argv[1:]
    parser = build_parser()
    try:
        _reject_raw_key_argument(argv)
        args = _parse_args(parser, argv, stdout, stderr)
        if not args.command:
            parser.print_help(stderr)
            return 2
        _reject_empty_provided_values(args)
        return _dispatch(args, stdout)
    except UsageError as exc:
        stderr.write(sanitize_text(exc.message) + "\n")
        return exc.exit_code
    except LedgerError as exc:
        stderr.write(sanitize_text(exc.message) + "\n")
        return exc.exit_code
    except BrokenPipeError:
        return 3
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        return 2
    except Exception:
        try:
            stderr.write(INTERNAL_ERROR_MESSAGE + "\n")
        except Exception:
            pass
        return INTERNAL_ERROR_EXIT


def _dispatch(args, stdout):
    fmt = args.format
    if args.command == "create":
        key = _key_from_args(args)
        if args.keyed and key is None:
            raise UsageError("creating a keyed ledger requires --key-env or --key-file")
        if (not args.keyed) and key is not None:
            raise UsageError("a key may be supplied only with --keyed")
        result = create_ledger(args.ledger, keyed=args.keyed, key=key)
        payload = {
            "alg": result["alg"],
            "count": result["count"],
            "head": result["head"],
            "keyed": result["keyed"],
            "ok": True,
            "path": args.ledger,
        }
        _emit(
            fmt,
            payload,
            [
                "created",
                "alg: %s" % result["alg"],
                "count: 0",
                "head: %s" % result["head"],
            ],
            stdout,
        )
        return 0

    if args.command == "append":
        key = _key_from_args(args)
        event = append_event(
            args.ledger,
            args.subject,
            args.purpose,
            args.decision,
            args.at,
            args.terms,
            key=key,
        )
        payload = {
            "alg": event["alg"],
            "at": event["at"],
            "decision": event["decision"],
            "hash": event["hash"],
            "ok": True,
            "prev": event["prev"],
            "purpose": event["purpose"],
            "seq": event["seq"],
            "subject": event["subject"],
            "terms": event["terms"],
        }
        _emit(
            fmt,
            payload,
            [
                "appended",
                "seq: %d" % event["seq"],
                "subject: %s" % event["subject"],
                "purpose: %s" % event["purpose"],
                "decision: %s" % event["decision"],
                "at: %s" % event["at"],
                "terms: %s" % event["terms"],
                "hash: %s" % event["hash"],
            ],
            stdout,
        )
        return 0

    if args.command == "verify":
        key = _key_from_args(args)
        result = verify_ledger(args.ledger, key=key, require_keyed=args.require_keyed)
        payload = {
            "alg": result["alg"],
            "count": result["count"],
            "head": result["head"],
            "keyed": result["keyed"],
            "ok": True,
        }
        _emit(
            fmt,
            payload,
            [
                "ok",
                "alg: %s" % result["alg"],
                "count: %d" % result["count"],
                "head: %s" % result["head"],
            ],
            stdout,
        )
        return 0

    if args.command == "status":
        key = _key_from_args(args)
        result = status_at(
            args.ledger,
            args.subject,
            args.purpose,
            args.at,
            key=key,
            require_keyed=args.require_keyed,
        )
        payload = dict(result)
        payload["ok"] = True
        if result["found"]:
            lines = [
                "status: %s" % result["status"],
                "subject: %s" % result["subject"],
                "purpose: %s" % result["purpose"],
                "query_at: %s" % result["at"],
                "event_at: %s" % result["event_at"],
                "terms: %s" % result["terms"],
                "seq: %d" % result["seq"],
            ]
        else:
            lines = [
                "status: none",
                "subject: %s" % result["subject"],
                "purpose: %s" % result["purpose"],
                "query_at: %s" % result["at"],
                "detail: no consent recorded",
            ]
        _emit(fmt, payload, lines, stdout)
        return 0

    if args.command == "checkpoint":
        key = _key_from_args(args)
        checkpoint = make_checkpoint(args.ledger, key=key, require_keyed=args.require_keyed)
        if args.output is not None:
            write_checkpoint_file(args.output, checkpoint)
        payload = {
            "alg": checkpoint["alg"],
            "count": checkpoint["count"],
            "digest": checkpoint["digest"],
            "head": checkpoint["head"],
            "kind": "checkpoint",
            "ok": True,
            "v": checkpoint["v"],
        }
        _emit(
            fmt,
            payload,
            [
                "checkpoint",
                "alg: %s" % checkpoint["alg"],
                "count: %d" % checkpoint["count"],
                "head: %s" % checkpoint["head"],
                "digest: %s" % checkpoint["digest"],
            ],
            stdout,
        )
        return 0

    if args.command == "check":
        key = _key_from_args(args)
        result = check_checkpoint(
            args.ledger,
            args.checkpoint,
            key=key,
            require_keyed=args.require_keyed,
        )
        payload = dict(result)
        _emit(
            fmt,
            payload,
            [
                "ok",
                "relation: %s" % result["relation"],
                "count: %d" % result["count"],
                "checkpoint_count: %d" % result["checkpoint_count"],
                "head: %s" % result["head"],
            ],
            stdout,
        )
        return 0

    raise UsageError("unknown command")
