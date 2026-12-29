# consent-ledger

> **Disclaimer:** Personal, non-commercial project created in my own time and personal capacity for educational and portfolio purposes only. All views and code are strictly my own and do not represent, and are not affiliated with or endorsed by, any past or present employer or organization.
>
> Nothing in this repository constitutes legal, regulatory, audit, or other professional advice, nor does it create any professional or client relationship. Everything is provided **"as is"**, without warranty of any kind (express or implied), with no guarantee of accuracy, completeness, or regulatory compliance. You should not rely on it for compliance or production decisions without qualified professional advice. Any use is strictly at your own risk, and to the fullest extent permitted by law I accept no liability for any loss, damage, or non-compliance arising from its use.

`consent-ledger` is a small, fully offline Python CLI and library for an append-only log of consent events. Another system can write the same documented format, or append through this library. The tool does not collect consent and has no end-user interface.

It uses only the Python standard library. It makes no network calls.

## Requirements

- Python 3.9 or later
- A Unix-like system. The tool uses POSIX advisory file locks (`fcntl`), `O_NOFOLLOW`, Unix permission bits such as `0600`, and checks for symbolic links and extra hard links. Those facilities are not available in the same form on non-Unix systems.
- No third-party packages

## Run from source

From the repository root, without installing:

```bash
python3 -m consent_ledger --help
python3 -m unittest discover -s tests -v
```

## What the ledger stores

Each ledger is a UTF-8 text file with LF line endings. Line 1 is a header. Each following line is one event. Every line is a canonical JSON object: sorted keys, no extra whitespace, no duplicate keys.

### Header

Unkeyed:

```json
{"alg":"sha256","kind":"header","v":1}
```

Keyed:

```json
{"alg":"hmac-sha256","kind":"header","mac":"<64 lowercase hex chars>","v":1}
```

The header MAC is HMAC-SHA256 over the canonical header object without the `mac` field.

### Event

```json
{"alg":"sha256","at":"2026-03-01T12:00:00+01:00","decision":"granted","hash":"<64 hex>","kind":"event","prev":"<64 hex>","purpose":"newsletter","seq":1,"subject":"subj_demo_01","terms":"terms-2026-01","v":1}
```

Required event fields:

| Field | Meaning |
| --- | --- |
| `subject` | Pseudonymous subject id |
| `purpose` | Purpose identifier, for example `newsletter` or `ads` |
| `decision` | `granted` or `revoked` |
| `at` | Event time; a timezone is required |
| `terms` | Version of the terms that were presented |
| `prev` | Hash of the previous event, or 64 zero hex digits for the first event |
| `seq` | 1-based event number |
| `hash` | SHA-256 or HMAC-SHA256 of the canonical event without the `hash` field |

`subject`, `purpose`, and `terms` are non-empty NFC strings of at most 128 characters, with no control characters, no invisible format characters, no Unicode direction controls, and no leading or trailing whitespace.

The first event has `seq` 1 and `prev` equal to 64 zero hex digits. Each later event has `seq` equal to the previous `seq` plus one, and `prev` equal to the previous event `hash`. That link is the chain.

## Timestamps

Every timestamp, in the ledger and in queries, must include a timezone. Naive timestamps are rejected.

Accepted forms:

- `YYYY-MM-DDTHH:MM:SSZ`
- `YYYY-MM-DDTHH:MM:SS±HH:MM`
- either form with 1 to 6 fractional-second digits

Offsets must be between `-14:00` and `+14:00`. Only ASCII digits are accepted, and the whole string must match. A trailing newline is rejected. Timestamps are compared as real instants after conversion to UTC, even when the written offsets differ. `2026-03-01T13:00:00+01:00` and `2026-03-01T12:00:00Z` are the same instant.

After conversion to UTC, the instant must fall within `0001-01-01T00:00:00Z` through `9999-12-31T23:59:59.999999Z`. A timestamp whose UTC equivalent is outside that range is rejected. Append, verify, and status accept and reject the same timestamps.

A new event whose instant is earlier than the latest event in the ledger is rejected. Equal instants are allowed.

## CLI

```text
python3 -m consent_ledger create LEDGER [--keyed] [--key-env NAME | --key-file PATH]
python3 -m consent_ledger append LEDGER --subject ID --purpose PURPOSE --decision granted|revoked --at TIME --terms VERSION [--key-env NAME | --key-file PATH]
python3 -m consent_ledger verify LEDGER [--key-env NAME | --key-file PATH] [--require-keyed] [--format text|json]
python3 -m consent_ledger status LEDGER --subject ID --purpose PURPOSE --at TIME [--key-env NAME | --key-file PATH] [--require-keyed] [--format text|json]
python3 -m consent_ledger checkpoint LEDGER [--output PATH] [--key-env NAME | --key-file PATH] [--require-keyed] [--format text|json]
python3 -m consent_ledger check LEDGER --checkpoint PATH [--key-env NAME | --key-file PATH] [--require-keyed] [--format text|json]
```

`--format` defaults to `text`. JSON output is a single object.

A flag or path that is present but empty is a usage error. An empty `--key-file` or `--key-env` is never treated as an unkeyed run. An empty `--output` is rejected. Errors for unknown or invalid arguments do not repeat the argument values.

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Broken chain, failed checkpoint comparison, or keyed-check failure |
| 2 | Usage error |
| 3 | Missing or unreadable file, invalid format, invalid timestamp, invalid encoding, or other controlled input error |
| 4 | Unexpected internal error |

A broken chain or any other error always exits with a code other than 0. Failures print a short message and no traceback. An unexpected internal error prints `internal error` and does not include input or keys. Invalid UTF-8 or lone surrogate characters in arguments, paths, or an environment key produce a controlled error.

### create

Creates a new ledger. The command refuses the path if anything already exists there, including a symlink or an empty directory. The new file is created with mode `0600`.

### append

Appends one event at the end of the ledger. Existing bytes are not rewritten. Append refuses a symlink and refuses a file with more than one hard link. If the chain is broken, or if any line cannot be parsed, append is refused.

### verify

Reads every line, checks the header, and walks the chain from the first event. The first broken point is reported: a changed event, a deleted middle event, a reordered event, an inserted event, or a timestamp that goes backwards.

Invalid lines are never skipped.

### status

Answers the status of one subject and one purpose at a given instant. The latest event for that subject and purpose whose time is at or before the query time decides the answer. If no such event exists, the status is `none` and the text output says that no consent is recorded.

If the chain is broken, or if any line cannot be parsed, status is refused.

### checkpoint and check

`checkpoint` computes a control value for the current end of the chain. The value binds the algorithm, the event count, and the hash of the last event (or the genesis hash if the ledger is empty). To use that value later with `check`, it must be saved to a file with `--output`. `check` reads a checkpoint file; a value that was only printed is not a stored checkpoint. Store the file separately from the ledger.

`check` compares a ledger with a stored checkpoint:

- If the ledger has fewer events than the checkpoint, the comparison fails. This is how removal of events from the end is detected, provided the checkpoint was stored separately.
- If the ledger has the same count, the last hash must equal the checkpoint head. A full rewrite that produces a different valid chain fails this comparison.
- If the ledger has more events than the checkpoint, the event at the checkpoint count must still have the checkpoint head hash, and the whole current chain must verify. In that case the result is `extended`: events were appended after the checkpoint, and the earlier prefix still matches. The checkpoint does not freeze later appends; it only anchors the prefix that existed when the checkpoint was taken.

A checkpoint file is created with mode `0600`. The command refuses to write a checkpoint over an existing path, including a symlink or hard link.

## Keyed integrity

Optional keyed integrity uses HMAC-SHA256. The key is read only from an environment variable named with `--key-env`, or from a file named with `--key-file`. The key value is never accepted as a command-line argument. The tool never writes the key to disk, logs, standard output, or error messages.

A trailing newline in a key file is ignored. The key must be at least 16 bytes and at most 4096 bytes. An empty environment value or an empty key file is rejected.

Rules:

- A keyed ledger cannot be verified, queried, appended, or checkpointed without the key.
- `--require-keyed` rejects a ledger that is not keyed, so a rewritten ledger that only looks unkeyed is not accepted.
- If a key is supplied, an unkeyed ledger is rejected.
- If a key is supplied, a ledger or checkpoint MAC that does not match that key is rejected.

## Library

```python
from consent_ledger import (
    append_event,
    check_checkpoint,
    create_ledger,
    make_checkpoint,
    status_at,
    verify_ledger,
)

create_ledger("ledger.jsonl")
append_event(
    "ledger.jsonl",
    "subj_demo_01",
    "newsletter",
    "granted",
    "2026-03-01T12:00:00+01:00",
    "terms-2026-01",
)
print(verify_ledger("ledger.jsonl"))
print(status_at("ledger.jsonl", "subj_demo_01", "newsletter", "2026-03-02T00:00:00Z"))
```

Pass `key=` as `bytes` of 16 to 4096 bytes when working with a keyed ledger. A string key, an empty key, or a key of the wrong length is an error and is never treated as unkeyed. The library raises `consent_ledger.LedgerError` on controlled failures.

## File rules

- Creating a ledger or writing a checkpoint never overwrites an existing path.
- The only allowed change to an existing ledger is an append of one new line.
- New files are created with mode `0600`.
- Ledger reads and appends refuse symlinks.
- Text output escapes control characters, invisible format characters, and Unicode direction controls.

## Threat model

The chain is a tamper-evidence mechanism for a local file. It is not a complete security boundary.

What verification can detect, if the ledger is read in full:

- A changed event, because the event hash or a later `prev` link fails
- A deleted event in the middle of the chain, because sequence numbers or `prev` links fail
- Reordered events
- An inserted event
- A timestamp that goes backwards relative to the previous event
- An unreadable or non-canonical line

What the chain does not detect by itself:

- An incorrect or backdated timestamp is detected by the chain only when it breaks order. A false time that still moves forward is accepted.
- Events removed from the end of the ledger leave a shorter but internally consistent chain. That truncation is detected only by comparing the ledger with a checkpoint that was stored separately.
- Anyone with full write access to an unkeyed ledger can rebuild the entire chain from scratch. That rewrite is detected only by comparing the ledger with a checkpoint that was stored separately.
- The tool does not prove that a recorded decision was actually given by a person, that the subject id maps to a real person, or that the writer was authorised.
- The tool does not keep the ledger confidential. Subject ids, purposes, and decisions are stored in the clear.
- The tool does not protect a ledger that an attacker can replace together with every separately stored checkpoint.

Keyed integrity raises the cost of a silent rewrite: without the key, a forger cannot produce a header MAC or event hashes that this tool will accept. Keyed integrity does not protect against:

- An attacker who has the key
- Disclosure of ledger contents
- Deletion of the whole ledger file
- Truncation or rewrite, unless a checkpoint is stored separately and the checker still has the key
- A false timestamp that preserves order
- Loss or leakage of the key from the environment, the key file, process memory, or backups

`--require-keyed` and the rule that a supplied key never accepts an unkeyed ledger exist so that a rewritten file cannot silently drop keyed protection.

## Limits

- Maximum line size: 4096 bytes
- Maximum ledger size: 16 MiB
- Maximum events: 100000
- Nested JSON objects deeper than the documented flat records are rejected
- JSON arrays, booleans, null, and floating-point numbers are rejected
