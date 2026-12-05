#!/usr/bin/env python3
"""serve.py [port] — docs/ at http://127.0.0.1:port/blog/, gzipped as GitHub Pages sends it."""
import gzip
import http.server
import os
import sys

WWW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs")


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = dict(http.server.SimpleHTTPRequestHandler.extensions_map,
                          **{".woff2": "font/woff2", ".webp": "image/webp", ".xml": "application/xml", ".svg": "image/svg+xml"})

    def log_message(self, *args):
        pass

    def do_GET(self):
        if not self.path.startswith("/blog/"):
            return self.send_error(404)
        path = self.translate_path(self.path[5:])
        if os.path.isdir(path):
            path = os.path.join(path, "index.html")
        if not os.path.isfile(path):
            return self.send_error(404)
        with open(path, "rb") as f:
            data = f.read()
        kind = self.guess_type(path)
        self.send_response(200)
        self.send_header("Content-Type", kind)
        if kind.startswith(("text/", "application/xml", "image/svg")):
            data = gzip.compress(data, 6)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    handler = lambda *a, **k: Handler(*a, directory=WWW, **k)
    Handler.directory = WWW
    http.server.ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever()
