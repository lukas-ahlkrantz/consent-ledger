"""Filesystem helpers that refuse links and overwrites."""

import fcntl
import os
import stat

from consent_ledger.errors import IoError, UsageError
from consent_ledger.limits import MAX_CHECKPOINT_BYTES, MAX_FILE_BYTES, MAX_KEY_BYTES
from consent_ledger.textutil import require_utf8_text, sanitize_text


def _display_path(path):
    return sanitize_text(path)


def require_path(path, field_name="path"):
    if not isinstance(path, str):
        raise UsageError("%s must be a string" % field_name)
    if path == "":
        raise UsageError("%s must not be empty" % field_name)
    require_utf8_text(path, field_name)
    return path


def _nofollow_flag():
    return getattr(os, "O_NOFOLLOW", 0)


def path_exists_nofollow(path):
    require_path(path)
    try:
        os.lstat(path)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        raise IoError("cannot inspect path: %s" % _display_path(path))


def _require_regular_stat(st, path, action):
    if stat.S_ISLNK(st.st_mode):
        raise IoError("refusing to %s a symlink: %s" % (action, _display_path(path)))
    if not stat.S_ISREG(st.st_mode):
        raise IoError("refusing to %s a non-regular file: %s" % (action, _display_path(path)))


def read_regular_file(path, max_bytes, action="read"):
    require_path(path)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise IoError("file not found: %s" % _display_path(path))
    except OSError:
        raise IoError("cannot inspect path: %s" % _display_path(path))

    _require_regular_stat(st, path, action)
    if st.st_size > max_bytes:
        raise IoError("file is too large: %s" % _display_path(path))

    flags = os.O_RDONLY | _nofollow_flag()
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        raise IoError("file not found: %s" % _display_path(path))
    except OSError:
        raise IoError("cannot open file: %s" % _display_path(path))

    try:
        fst = os.fstat(fd)
        _require_regular_stat(fst, path, action)
        if fst.st_size > max_bytes:
            raise IoError("file is too large: %s" % _display_path(path))
        chunks = []
        remaining = max_bytes + 1
        while remaining > 0:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        if len(data) > max_bytes:
            raise IoError("file is too large: %s" % _display_path(path))
        return data
    finally:
        os.close(fd)


def read_ledger_bytes(path):
    return read_regular_file(path, MAX_FILE_BYTES, action="read")


def read_checkpoint_bytes(path):
    return read_regular_file(path, MAX_CHECKPOINT_BYTES, action="read")


def read_key_bytes(path):
    data = read_regular_file(path, MAX_KEY_BYTES, action="read")
    return data


def create_exclusive_file(path, data):
    require_path(path)
    if path_exists_nofollow(path):
        raise IoError("path already exists: %s" % _display_path(path))
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _nofollow_flag()
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        raise IoError("path already exists: %s" % _display_path(path))
    except OSError:
        raise IoError("cannot create file: %s" % _display_path(path))

    try:
        os.fchmod(fd, 0o600)
        written = 0
        view = memoryview(data)
        while written < len(data):
            n = os.write(fd, view[written:])
            if n <= 0:
                raise IoError("short write: %s" % _display_path(path))
            written += n
        os.fsync(fd)
    except Exception:
        os.close(fd)
        try:
            os.unlink(path)
        except OSError:
            pass
        raise
    else:
        os.close(fd)


def open_ledger_for_append(path):
    require_path(path)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise IoError("file not found: %s" % _display_path(path))
    except OSError:
        raise IoError("cannot inspect path: %s" % _display_path(path))

    _require_regular_stat(st, path, "append to")
    if st.st_nlink != 1:
        raise IoError("refusing to append to a file with multiple hard links: %s" % _display_path(path))

    flags = os.O_RDWR | os.O_APPEND | _nofollow_flag()
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        raise IoError("file not found: %s" % _display_path(path))
    except OSError:
        raise IoError("cannot open file for append: %s" % _display_path(path))

    try:
        fst = os.fstat(fd)
        _require_regular_stat(fst, path, "append to")
        if fst.st_nlink != 1:
            raise IoError(
                "refusing to append to a file with multiple hard links: %s" % _display_path(path)
            )
        if fst.st_size > MAX_FILE_BYTES:
            raise IoError("file is too large: %s" % _display_path(path))
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError:
            raise IoError("cannot lock file: %s" % _display_path(path))
    except Exception:
        os.close(fd)
        raise
    return fd


def append_bytes(fd, data, path):
    written = 0
    view = memoryview(data)
    while written < len(data):
        n = os.write(fd, view[written:])
        if n <= 0:
            raise IoError("short write: %s" % _display_path(path))
        written += n
    os.fsync(fd)


def read_fd_bytes(fd, max_bytes, path):
    os.lseek(fd, 0, os.SEEK_SET)
    chunks = []
    remaining = max_bytes + 1
    while remaining > 0:
        chunk = os.read(fd, min(65536, remaining))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    data = b"".join(chunks)
    if len(data) > max_bytes:
        raise IoError("file is too large: %s" % _display_path(path))
    return data
