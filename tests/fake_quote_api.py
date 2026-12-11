"""Local fake quote API server for deterministic, offline testing.

Supports switching modes at runtime:
- normal: returns a sequence of distinct quotes
- repeat: always returns the same quote
- http500: returns HTTP 500
- timeout: sleeps longer than QUOTE_API_TIMEOUT
- badjson: returns malformed JSON
- missingfields: returns JSON missing the "quote" field
- wrongtypes: returns JSON where "quote"/"author" are not strings
- xss: returns a quote containing HTML/special characters to verify escaping
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
from typing import Dict, List, Optional


SAMPLE_QUOTES: List[Dict[str, object]] = [
    {"id": 1, "quote": "Simplicity is the ultimate sophistication.", "author": "Leonardo da Vinci"},
    {"id": 2, "quote": "Well begun is half done.", "author": "Aristotle"},
    {"id": 3, "quote": "The secret of getting ahead is getting started.", "author": "Mark Twain"},
    {"id": 4, "quote": "Action is the foundational key to all success.", "author": "Pablo Picasso"},
    {"id": 5, "quote": "Quality is not an act, it is a habit.", "author": "Will Durant"},
    {"id": 6, "quote": "Done is better than perfect.", "author": "Sheryl Sandberg"},
    {"id": 7, "quote": "Make it work, make it right, make it fast.", "author": "Kent Beck"},
    {"id": 8, "quote": "Stay hungry, stay foolish.", "author": "Whole Earth Epilog"},
    {"id": 9, "quote": "What gets measured gets managed.", "author": "Peter Drucker"},
    {"id": 10, "quote": "First, solve the problem. Then, write the code.", "author": "John Johnson"},
    {"id": 11, "quote": "Talk is cheap. Show me the code.", "author": "Linus Torvalds"},
    {"id": 12, "quote": "Programs must be written for people to read.", "author": "Harold Abelson"},
    {"id": 13, "quote": "Premature optimization is the root of all evil.", "author": "Donald Knuth"},
    {"id": 14, "quote": "Everything should be made as simple as possible, but not simpler.", "author": "Albert Einstein"},
    {"id": 15, "quote": "Knowledge is power.", "author": "Francis Bacon"},
]


class FakeQuoteState:
    """Thread-safe state shared between the test runner and HTTP handler."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.mode = "normal"
        self.index = 0
        self.timeout_seconds = 2.5

    def set_mode(self, mode: str, timeout_seconds: Optional[float] = None) -> None:
        with self.lock:
            self.mode = mode
            if timeout_seconds is not None:
                self.timeout_seconds = timeout_seconds

    def next_normal_quote(self) -> Dict[str, object]:
        with self.lock:
            quote = SAMPLE_QUOTES[self.index % len(SAMPLE_QUOTES)]
            self.index += 1
            return quote


class _FakeQuoteHandler(BaseHTTPRequestHandler):
    state: FakeQuoteState

    def do_GET(self) -> None:  # noqa: N802
        with self.state.lock:
            mode = self.state.mode
            timeout_seconds = self.state.timeout_seconds

        if mode == "http500":
            self._send_text(500, "Internal Server Error")
            return

        if mode == "timeout":
            time.sleep(timeout_seconds)
            self._send_json(200, SAMPLE_QUOTES[0])
            return

        if mode == "badjson":
            self._send_text(200, "{this is not valid json")
            return

        if mode == "missingfields":
            self._send_json(200, {"id": 99, "author": "Missing Quote Author"})
            return

        if mode == "wrongtypes":
            self._send_json(200, {"id": 99, "quote": 12345, "author": ["not", "string"]})
            return

        if mode == "repeat":
            self._send_json(200, SAMPLE_QUOTES[0])
            return

        if mode == "xss":
            self._send_json(200, {"id": 404, "quote": "<b>hi</b>", "author": "Tom & Jerry <3"})
            return

        # Default: normal sequence of distinct quotes
        self._send_json(200, self.state.next_normal_quote())

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/__mode":
            self._send_text(404, "Not Found")
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8") if length else "{}"
        payload = json.loads(body)
        self.state.set_mode(
            payload.get("mode", "normal"),
            payload.get("timeout_seconds"),
        )
        self._send_json(200, {"mode": self.state.mode})

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        # Silence noisy HTTP logs during test runs.
        return

    def _send_json(self, status: int, data: Dict[str, object]) -> None:
        encoded = json.dumps(data).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass

    def _send_text(self, status: int, text: str) -> None:
        encoded = text.encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass


class FakeQuoteAPIServer:
    """Manage a background FakeQuoteAPIServer bound to an ephemeral free port."""

    def __init__(self) -> None:
        self.state = FakeQuoteState()
        handler_cls = type(
            "BoundFakeQuoteHandler",
            (_FakeQuoteHandler,),
            {"state": self.state},
        )
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/quotes/random"
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self) -> "FakeQuoteAPIServer":
        self._thread.start()
        return self

    def set_mode(self, mode: str, timeout_seconds: Optional[float] = None) -> None:
        self.state.set_mode(mode, timeout_seconds)

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


if __name__ == "__main__":
    server = FakeQuoteAPIServer().start()
    print(f"Fake quote API running at {server.url}")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        server.stop()
