"""Durable storage and state transfer.

The journal is a text file of JSON lines: a base snapshot, then one line for
each completed keyed request, holding its response and the change it made. A
line is written and synced before the response is sent. A line cut short by a
kill was never answered and is dropped on load.

A reply is [caller, key, path, body digest, status, response text].

An export is compressed, because up to 50 clients may fetch it at once, and
signed, so that only a document this service produced is imported. It is built
in two steps so that requests making changes barely wait for it: capture()
copies what is needed under the service lock, build() works on the copy. The
replies are compressed once, as they are remembered, not at each export.

An export of the stage-1 service is also accepted.
"""

import base64
import hashlib
import hmac
import json
import os
import zlib

from app.state import State, upgrade_stage1
from app import validate as v

FORMAT = "exposure-state-4"
STAGE_1_FORMAT = "exposure-state-3"
# Fixed so that any instance of this service accepts another's export.
_EXPORT_KEY = b"exposure-state-transfer-v1"
_sync = getattr(os, "fdatasync", os.fsync)


def dumps(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False)


def _mac(*parts):
    """Signature of the dot-joined parts, none of which contains a dot."""
    mac = hmac.new(_EXPORT_KEY, parts[0].encode("ascii"), hashlib.sha256)
    for part in parts[1:]:
        mac.update(b".")
        mac.update(part.encode("ascii"))
    return mac.hexdigest()


def _text(data):
    return base64.b64encode(data).decode("ascii")


def _unpack(text):
    return zlib.decompress(base64.b64decode(text))


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


class Store:
    """Not thread safe: the caller holds one lock around every use.

    The exceptions serve exports: reading `builds`, shared_export() and
    build() need no service lock, but only one build may run at a time.
    """

    def __init__(self, directory):
        os.makedirs(directory, exist_ok=True)
        self.directory = directory
        self.path = os.path.join(directory, "journal.jsonl")
        self.fd = None
        self.version = 0        # grows with every change
        self.builds = 0         # exports captured so far
        self._export = None     # (build number, version, document)
        if os.path.exists(self.path):
            self._load()
        else:
            self.replace(State(), [])

    def _clear(self, state):
        self.state = state
        self.replies = {}
        # The replies of an export, comma separated, compressed as they come.
        self._packer = zlib.compressobj(1)
        self._packed = []
        self._separator = b""
        self.version += 1

    def _remember(self, reply, line):
        caller, key, path, body_digest, status, response = reply
        self.replies[(caller, key)] = (path, body_digest, status, response)
        chunk = self._packer.compress(self._separator + line.encode("ascii"))
        if chunk:
            self._packed.append(chunk)
        self._separator = b","
        self.version += 1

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
            out.write(('{"s":%s}\n' % state.snapshot_text()).encode("ascii"))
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

    def shared_export(self, arrived):
        """A built export this request may be given, or None.

        `arrived` is `builds` as the request came in. A document is shared when
        nothing has changed since it was captured, or when it was captured
        after this request arrived: it then shows a state that held while the
        request was in flight.
        """
        export = self._export
        if export is not None:
            built, version, document = export
            if version == self.version or built > arrived:
                return document
        return None

    def capture(self):
        """Copy, under the service lock, what an export of this moment needs."""
        self.builds += 1
        stream = b"".join(self._packed)
        self._packed = [stream]
        replies = stream + self._packer.copy().flush()
        return self.builds, self.version, self.state.snapshot_text(), replies

    def build(self, captured):
        built, version, state_text, replies = captured
        state_data = _text(zlib.compress(state_text.encode("ascii"), 1))
        replies_data = _text(replies)
        document = (
            '{"format":"%s","mac":"%s","state":"%s","replies":"%s"}'
            % (FORMAT, _mac(FORMAT, state_data, replies_data), state_data, replies_data)
        ).encode("ascii")
        self._export = (built, version, document)
        return document

    def import_document(self, document):
        names = ("format", "mac", "state", "replies")
        v.fields(document, names)
        values = [document[name] for name in names]
        if not all(isinstance(x, str) and x.isascii() for x in values):
            raise v.invalid("not an export of this service")
        kind, mac, state_data, replies_data = values
        if kind == FORMAT:
            signed = (FORMAT, state_data, replies_data)
        elif kind == STAGE_1_FORMAT:
            signed = (state_data, replies_data)
        else:
            raise v.invalid("not an export of this service")
        if not hmac.compare_digest(mac, _mac(*signed)):
            raise v.invalid("not an export of this service")
        # Signed by this service, so its contents can be trusted.
        data = json.loads(_unpack(state_data))
        if kind == STAGE_1_FORMAT:
            data = upgrade_stage1(data)
        replies = json.loads(b"[" + _unpack(replies_data) + b"]")
        self.replace(State.from_snapshot(data), replies)
