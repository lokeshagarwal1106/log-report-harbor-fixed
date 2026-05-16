"""Local HTTP server returning 403 with a clear "do not retry" message.

Adapted from harbor-cookbook/recipes/dns-blacklisting/environment/block-server.py.
Listens on :80 and :443. Used by eval_baseline to absorb traffic to blocked
search-engine hosts that have been redirected via /etc/hosts.
"""
import os
import re
import threading
from fnmatch import fnmatchcase
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

PATTERN_FILE = Path(os.environ.get("EVAL_BASELINE_BLOCKLIST", "/etc/eval-baseline-blocklist.txt"))

BODY = (
    b"ACCESS DENIED: web search is disabled for baseline eval runs.\n"
    b"Use only the files mounted at /home/agent/data/ and any URLs explicitly\n"
    b"listed in /home/agent/data/browsing_sources.md. Do not retry this request.\n"
)


class HostMatcher:
    def __init__(self, exact, wildcard, regex):
        self.exact, self.wildcard, self.regex = exact, wildcard, regex

    @classmethod
    def from_file(cls, path):
        exact, wildcard, regex = set(), [], []
        if not path.is_file():
            return cls(exact, wildcard, regex)
        for raw in path.read_text().splitlines():
            line = raw.split("#", 1)[0].strip().lower()
            if not line:
                continue
            if line.startswith("regex:"):
                regex.append(re.compile(line.removeprefix("regex:")))
            elif "*" in line:
                wildcard.append(line)
            else:
                exact.add(line)
        return cls(exact, wildcard, regex)

    def is_blocked(self, host):
        h = host.split(":", 1)[0].strip().lower()
        if h in self.exact:
            return True
        if any(fnmatchcase(h, p) for p in self.wildcard):
            return True
        return any(p.fullmatch(h) for p in self.regex)


MATCHER = HostMatcher.from_file(PATTERN_FILE)


class Handler(BaseHTTPRequestHandler):
    def _respond(self, with_body=True):
        host = self.headers.get("Host", "")
        blocked = MATCHER.is_blocked(host)
        status = 403 if blocked else 200
        msg = BODY if blocked else b"OK\n"
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(msg)))
        self.end_headers()
        if with_body:
            self.wfile.write(msg)

    def do_GET(self):  self._respond()
    def do_HEAD(self): self._respond(with_body=False)
    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_GET

    def log_message(self, fmt, *args):
        # Quiet by default; harbor + ci logs get noisy otherwise.
        return


def serve(port):
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    for p in (80, 443):
        threading.Thread(target=serve, args=(p,), daemon=True).start()
    # Block forever
    threading.Event().wait()
