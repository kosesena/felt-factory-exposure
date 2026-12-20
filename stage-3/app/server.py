"""The HTTP layer: read a request, hand it to the service, write the answer."""

import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app import dashboard

MAX_BODY = 512 * 1024 * 1024
_FAILURE = b'{"error":{"code":"internal","message":"internal error"}}'


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    timeout = 75

    def log_message(self, *args):
        pass

    def _read_chunked(self):
        chunks, total = [], 0
        while True:
            size = int(self.rfile.readline(1024).split(b";")[0].strip(), 16)
            if size == 0:
                while self.rfile.readline(65536) not in (b"\r\n", b"\n", b""):
                    pass
                return b"".join(chunks)
            total += size
            if size < 0 or total > MAX_BODY:
                raise ValueError("body too large")
            chunk = self.rfile.read(size)
            if len(chunk) != size:
                raise ValueError("truncated body")
            chunks.append(chunk)
            self.rfile.readline(8)

    def _read_body(self):
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            return self._read_chunked()
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= MAX_BODY:
            raise ValueError("bad length")
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError("truncated body")
        return body

    def _serve(self):
        try:
            body = self._read_body()
        except ValueError:
            # The stream position is unknown, so the connection cannot be reused.
            self.close_connection = True
            self._answer(
                422,
                b'{"error":{"code":"validation_failed","message":"unreadable body"}}',
            )
            return
        try:
            page = dashboard.serve(self.path) if self.command == "GET" else None
            if page is not None:
                self._answer(200, *page)
                return
            status, payload = self.server.service.handle(
                self.command,
                self.path,
                self.headers.get("Authorization"),
                self.headers.get("Idempotency-Key"),
                body,
            )
        except Exception:
            traceback.print_exc()
            status, payload = 500, _FAILURE
        self._answer(status, payload)

    def _answer(self, status, payload, content_type="application/json"):
        head = [f"HTTP/1.1 {status} {self.responses.get(status, ('',))[0]}"]
        if status != 204:
            head.append(f"Content-Type: {content_type}")
            head.append(f"Content-Length: {len(payload)}")
        if self.close_connection:
            head.append("Connection: close")
        header = ("\r\n".join(head) + "\r\n\r\n").encode("latin-1")
        if len(payload) > 65536:
            # Not copied: many clients may be sent the same export at once.
            self.wfile.write(header)
            self.wfile.write(payload)
        else:
            # One write, so keep-alive clients never wait on a delayed ACK.
            self.wfile.write(header + payload)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _serve


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def __init__(self, address, service):
        super().__init__(address, Handler)
        self.service = service
