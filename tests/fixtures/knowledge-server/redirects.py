import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Final

REDIRECT_PREFIX: Final = "/redirect/"
HOST: Final = "127.0.0.1"
TARGETS: Final = {
    "to-guide": "/dns-guide.html",
    "metadata-http": "http://169.254.169.254/latest/meta-data/",
    "metadata-https": "https://169.254.169.254/latest/meta-data/",
    "metadata-scheme-relative": "//169.254.169.254/latest/meta-data/",
    "rfc1918-10": "https://10.0.0.5/admin",
    "rfc1918-192": "https://192.168.1.1/",
    "rfc1918-172": "https://172.16.0.1/",
    "link-local-v6": "https://[fe80::1]/",
    "unique-local-v6": "https://[fd00::1]/",
    "carrier-grade-nat": "https://100.64.0.1/",
    "file": "file:///etc/passwd",
    "gopher": "gopher://10.0.0.1:6379/_INFO",
    "loop": "/redirect/loop",
}


class FixtureHandler(SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        target = TARGETS.get(self.path.removeprefix(REDIRECT_PREFIX)) if self.path.startswith(REDIRECT_PREFIX) else None
        if target is None:
            super().do_GET()
            return
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Content-Length", "0")
        self.end_headers()


def main() -> None:
    port = int(sys.argv[1])
    directory = sys.argv[2]
    server = ThreadingHTTPServer((HOST, port), partial(FixtureHandler, directory=directory))
    server.serve_forever()


if __name__ == "__main__":
    main()
