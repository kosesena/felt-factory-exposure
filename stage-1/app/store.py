"""Durable storage and state transfer.

The journal is a text file of JSON lines: a base snapshot, then one line for
each completed keyed request, holding its response and the change it made. A
line is written and synced before the response is sent. A line cut short by a
kill was never answered and is dropped on load.

A reply is [caller, key, path, body digest, status, response text].
"""

import hashlib
import hmac
import json
import os

from app.state import State
from app import validate as v

FORMAT = "exposure-state-1"
# Fixed so that any instance of this service accepts another's export.
_EXPORT_KEY = b"exposure-state-transfer-v1"
_sync = getattr(os, "fdatasync", os.fsync)


def dumps(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False)


def _canonical(value):
    """Key order does not matter: a client may reorder the export's objects."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _mac(state_text, replies_digest):
    message = (state_text + "\n" + replies_digest).encode("ascii")
    return hmac.new(_EXPORT_KEY, message, hashlib.sha256).hexdigest()


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


class Store:
    """Not thread safe: the caller holds one lock around every use."""

    def __init__(self, directory):
        os.makedirs(directory, exist_ok=True)
        self.directory = directory
        self.path = os.path.join(directory, "journal.jsonl")
        self.fd = None
        if os.path.exists(self.path):
            self._load()
        else:
            self.replace(State(), [])

    def _clear(self, state):
        self.state = state
        self.replies = {}
        self.lines = []
        self.digest = hashlib.sha256()

    def _remember(self, reply, line):
        caller, key, path, body_digest, status, response = reply
        self.replies[(caller, key)] = (path, body_digest, status, response)
        self.lines.append(line)
        self.digest.update(line.encode("ascii") + b"\n")

    def _open(self):
        if self.fd is not None:
            os.close(self.fd)
        self.fd = os.open(self.path, os.O_WRONLY | os.O_APPEND)

    def _load(self):
        good = 0
        with open(self.path, "rb") as journal:
            for number, raw in enumerate(journal):
                if not raw.endswith(b"\n"):
                    break
                try:
                    record = json.loads(raw)
                except ValueError:
                    break
                if number == 0:
                    self._clear(State.from_snapshot(record["s"]))
                else:
                    self._remember(record["r"], dumps(record["r"]))
                    if record.get("e") is not None:
                        self.state.apply(record["e"])
                good += len(raw)
        if not good:
            # The base line is only ever installed by an atomic rename.
            raise RuntimeError("journal has no readable base state")
        os.truncate(self.path, good)
        self._open()

    def append(self, reply, event):
        """Make a completed request durable. Its event is already applied."""
        line = dumps(reply)
        record = '{"r":%s,"e":%s}\n' % (line, dumps(event))
        size = os.fstat(self.fd).st_size
        try:
            _write_all(self.fd, record.encode("ascii"))
            _sync(self.fd)
        except BaseException:
            os.ftruncate(self.fd, size)
            self._load()  # forget the change that was not stored
            raise
        self._remember(reply, line)

    def replace(self, state, replies):
        """Install a whole new state atomically (reset and import)."""
        lines = [dumps(reply) for reply in replies]
        temporary = self.path + ".new"
        with open(temporary, "wb") as out:
            out.write(('{"s":%s}\n' % dumps(state.snapshot())).encode("ascii"))
            for line in lines:
                out.write(('{"r":%s}\n' % line).encode("ascii"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, self.path)
        directory = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        self._clear(state)
        for reply, line in zip(replies, lines):
            self._remember(reply, line)
        self._open()

    def export(self):
        state_text = _canonical(self.state.snapshot())
        mac = _mac(state_text, self.digest.hexdigest())
        document = '{"format":"%s","mac":"%s","state":%s,"replies":[%s]}' % (
            FORMAT,
            mac,
            state_text,
            ",".join(self.lines),
        )
        return document.encode("ascii")

    def import_document(self, document):
        v.fields(document, ("format", "mac", "state", "replies"))
        mac = document["mac"]
        replies = v.array(document["replies"])
        if document["format"] != FORMAT or not isinstance(mac, str) or not mac.isascii():
            raise v.invalid("not an export of this service")
        try:
            digest = hashlib.sha256()
            for reply in replies:
                digest.update(dumps(reply).encode("ascii") + b"\n")
            expected = _mac(_canonical(document["state"]), digest.hexdigest())
        except (ValueError, RecursionError):
            raise v.invalid("not an export of this service") from None
        if not hmac.compare_digest(mac, expected):
            raise v.invalid("not an export of this service")
        self.replace(State.from_snapshot(document["state"]), replies)
