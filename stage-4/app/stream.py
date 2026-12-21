"""A comma-separated list of JSON texts, compressed as it grows.

Exports carry long append-only lists (replies and history). Compressing each
item once, when it is added, keeps the cost of an export independent of them.
"""

import zlib


class Stream:
    def __init__(self):
        self._packer = zlib.compressobj(1)
        self._chunks = []
        self._separator = b""

    def add(self, text):
        self.add_bytes(text.encode("ascii"))

    def add_bytes(self, data):
        """Add one item, or several already separated by commas."""
        if not data:
            return
        chunk = self._packer.compress(self._separator + data)
        if chunk:
            self._chunks.append(chunk)
        self._separator = b","

    def blob(self):
        """The compressed list as it stands now; adding can go on afterwards."""
        stored = b"".join(self._chunks)
        self._chunks = [stored]
        return stored + self._packer.copy().flush()

    def text(self):
        """The list as a JSON array."""
        return "[%s]" % zlib.decompress(self.blob()).decode("ascii")
