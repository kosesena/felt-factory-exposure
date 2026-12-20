"""Durable storage and state transfer.

The journal is a text file of JSON lines: a base snapshot, then one line for
each completed keyed request, holding its response and the change it made. A
line is written and synced before the response is sent. A line cut short by a
kill was never answered and is dropped on load.

A reply is [caller, key, path, body digest, status, response text].

An export is compressed, because up to 50 clients may fetch it at once, and
signed, so that only a document this service produced is imported.
"""

import base64
import hashlib
import hmac
import json
import os
import zlib

from app.state import State
from app import validate as v

FORMAT = "exposure-state-2"
# Fixed so that any instance of this service accepts another's export.
_EXPORT_KEY = b"exposure-state-transfer-v1"
_sync = getattr(os, "fdatasync", os.fsync)


def dumps(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False)


def _mac(data):
    return hmac.new(_EXPORT_KEY, data.encode("ascii"), hashlib.sha256).hexdigest()


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


class Store:
    """Not thread safe: the caller holds one lock around every use.

    The one exception is reading `builds` before taking the lock, see export().
    """

    def __init__(self, directory):
        os.makedirs(directory, exist_ok=True)
        self.directory = directory
        self.path = os.path.join(directory, "journal.jsonl")
        self.fd = None
        self.builds = 0         # exports built so far
        self._export = None     # (build number, document)
        self._current = False   # nothing has changed since that build
        if os.path.exists(self.path):
            self._load()
        else:
            self.replace(State(), [])

    def _clear(self, state):
        self.state = state
        self.replies = {}
        self.lines = []
        self._current = False

    def _remember(self, reply, line):
        caller, key, path, body_digest, status, response = reply
        self.replies[(caller, key)] = (path, body_digest, status, response)
        self.lines.append(line)
        self._current = False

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

    def export(self, arrived):
        """The export document. `arrived` is `builds` as the request came in.

        A document is shared when nothing has changed since it was built, or
        when it was built after this request arrived: it then shows a state
        that held while the request was in flight. So a burst of exports
        costs at most two builds, even with changes running alongside.
        """
        if self._export is not None:
            built, document = self._export
            if self._current or built > arrived:
                return document
        self.builds += 1
        payload = '{"state":%s,"replies":[%s]}' % (
            dumps(self.state.snapshot()),
            ",".join(self.lines),
        )
        data = base64.b64encode(zlib.compress(payload.encode("ascii"), 1)).decode("ascii")
        document = (
            '{"format":"%s","mac":"%s","data":"%s"}' % (FORMAT, _mac(data), data)
        ).encode("ascii")
        self._export = (self.builds, document)
        self._current = True
        return document

    def import_document(self, document):
        v.fields(document, ("format", "mac", "data"))
        mac, data = document["mac"], document["data"]
        if not (
            document["format"] == FORMAT
            and isinstance(mac, str)
            and isinstance(data, str)
            and mac.isascii()
            and data.isascii()
            and hmac.compare_digest(mac, _mac(data))
        ):
            raise v.invalid("not an export of this service")
        # Signed by this service, so its contents can be trusted.
        payload = json.loads(zlib.decompress(base64.b64decode(data)))
        self.replace(State.from_snapshot(payload["state"]), payload["replies"])
