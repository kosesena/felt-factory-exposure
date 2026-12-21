"""Durable storage and state transfer.

The journal is a text file of JSON lines: a base snapshot with its history,
then one line for each completed keyed request, holding its response and the
change it made. A line is written and synced before the response is sent. A
line cut short by a kill was never answered and is dropped on load.

A plan first gets a line with no response, when it is accepted, and its line
with the response once it has been searched. Between the two it is pending.

A reply is [caller, key, path, body digest, status, response text].

An export is compressed, because up to 50 clients may fetch it at once, and
signed, so that only a document this service produced is imported. It is built
in two steps so that requests making changes barely wait for it: capture()
copies what is needed under the service lock, build() works on the copy. The
replies and the history only grow, and are compressed once, as they do.

Exports of the stage-1 and stage-2 services are also accepted.
"""

import base64
import gc
import hashlib
import hmac
import json
import os
import zlib
from contextlib import contextmanager

from app.state import State, upgrade_stage1, upgrade_stage2, upgrade_stage3
from app.stream import Stream
from app import validate as v

FORMAT = "exposure-state-7"
STAGE_3_FORMAT = "exposure-state-6"
STAGE_2_FORMAT = "exposure-state-4"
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


@contextmanager
def _bulk():
    """Loading a whole history makes millions of objects and no cycles:
    collecting while it is built only costs time."""
    gc.disable()
    try:
        yield
    finally:
        gc.freeze()
        gc.enable()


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
        self.generation = 0     # grows when reset or import replaces the state
        self.version = 0        # grows with every change
        self.builds = 0         # exports captured so far
        self._export = None     # (build number, version, document)
        if os.path.exists(self.path):
            with _bulk():
                self._load()
        else:
            self.replace(State(), [])

    def _clear(self, state):
        self.state = state
        self.replies = {}
        self._reply_stream = Stream()  # the replies as an export carries them
        self.version += 1

    def _remember(self, reply, line):
        caller, key, path, body_digest, status, response = reply
        self.replies[(caller, key)] = (path, body_digest, status, response)
        self._reply_stream.add(line)
        self.version += 1

    def _open(self):
        if self.fd is not None:
            os.close(self.fd)
        self.fd = os.open(self.path, os.O_WRONLY | os.O_APPEND)

    def _load(self):
        good = 0
        records = []
        with open(self.path, "rb") as journal:
            for raw in journal:
                if not raw.endswith(b"\n"):
                    break
                try:
                    records.append(json.loads(raw))
                except ValueError:
                    break
                good += len(raw)
        if not records:
            # The base line is only ever installed by an atomic rename.
            raise RuntimeError("journal has no readable base state")
        self._clear(State.from_snapshot(records[0]["s"], records[0]["h"]))
        # A day is planned once, so a plan line settles that day's acceptance.
        searched = {
            record["e"]["day"]
            for record in records[1:]
            if record.get("e") and record["e"]["type"] == "plan"
        }
        for record in records[1:]:
            if "r" in record:
                self._remember(record["r"], dumps(record["r"]))
            event = record.get("e")
            if event is None:
                continue
            if event["type"] == "accept":
                # Still pending: keep the state it has to be searched in.
                inputs = "" if event["day"] in searched else self.state.snapshot_text(False)
                event = {**event, "inputs": inputs}
            self.state.apply(event)
        os.truncate(self.path, good)
        self._open()

    def _write(self, record):
        """Put one line on disk, or leave the state as the disk has it."""
        size = os.fstat(self.fd).st_size
        try:
            _write_all(self.fd, record.encode("ascii"))
            _sync(self.fd)
        except BaseException:
            os.ftruncate(self.fd, size)
            self._load()  # forget the change that was not stored
            raise

    def append(self, reply, event):
        """Make a completed request durable. Its event is already applied."""
        line = dumps(reply)
        self._write('{"r":%s,"e":%s}\n' % (line, dumps(event)))
        self._remember(reply, line)

    def append_accept(self, event):
        """Make an accepted plan durable, before anything can depend on it."""
        self._write('{"e":%s}\n' % dumps(event))
        self.version += 1

    def replace(self, state, replies):
        """Install a whole new state atomically (reset and import)."""
        lines = [dumps(reply) for reply in replies]
        temporary = self.path + ".new"
        base = '{"s":%s,"h":%s}\n' % (state.snapshot_text(), state.history.text())
        with open(temporary, "wb") as out:
            out.write(base.encode("ascii"))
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
        self.generation += 1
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
        return (
            self.builds,
            self.version,
            self.state.snapshot_text(),
            self._reply_stream.blob(),
            self.state.history.blob(),
        )

    def build(self, captured):
        built, version, state_text, replies, history = captured
        parts = [
            _text(zlib.compress(state_text.encode("ascii"), 1)),
            _text(replies),
            _text(history),
        ]
        document = (
            '{"format":"%s","mac":"%s","state":"%s","replies":"%s","history":"%s"}'
            % (FORMAT, _mac(FORMAT, *parts), *parts)
        ).encode("ascii")
        self._export = (built, version, document)
        return document

    def import_document(self, document):
        refused = v.invalid("not an export of this service")
        v.fields(document, ("format", "mac", "state", "replies"), ("history",))
        if not all(isinstance(x, str) and x.isascii() for x in document.values()):
            raise refused
        kind = document["format"]
        state_data, replies_data = document["state"], document["replies"]
        if kind in (FORMAT, STAGE_3_FORMAT) and "history" in document:
            signed = (kind, state_data, replies_data, document["history"])
        elif kind == STAGE_2_FORMAT and "history" not in document:
            signed = (STAGE_2_FORMAT, state_data, replies_data)
        elif kind == STAGE_1_FORMAT and "history" not in document:
            signed = (state_data, replies_data)
        else:
            raise refused
        if not hmac.compare_digest(document["mac"], _mac(*signed)):
            raise refused
        # Signed by this service, so its contents can be trusted.
        with _bulk():
            data = json.loads(_unpack(state_data))
            history, history_text = [], None
            if kind in (FORMAT, STAGE_3_FORMAT):
                unpacked = _unpack(document["history"])
                history = json.loads(b"[" + unpacked + b"]")
                if kind == FORMAT:
                    history_text = unpacked
            else:
                if kind == STAGE_1_FORMAT:
                    data = upgrade_stage1(data)
                data = upgrade_stage2(data)
            if kind != FORMAT:
                data, history = upgrade_stage3(data, history)
            replies = json.loads(b"[" + _unpack(replies_data) + b"]")
            state = State.from_snapshot(data, history, history_text)
            del history, history_text
            self.replace(state, replies)
