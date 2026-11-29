"""Regenerates data.json from the code, then serves the map locally.

uv run python tools/infra_map/serve.py            # http://127.0.0.1:8765
uv run python tools/infra_map/serve.py --port 9000 --no-build
"""

import argparse
import functools
import http.server
import webbrowser

from build import HERE
from build import main as build

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, default=8765)
parser.add_argument(
    "--no-build", action="store_true", help="reuse the existing data.json"
)
parser.add_argument("--open", action="store_true", help="open the browser")
args = parser.parse_args()

if not args.no_build:
    build()


class NoCache(http.server.SimpleHTTPRequestHandler):
    # Without this, the browser keeps a stale index.html after a pull.
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


handler = functools.partial(NoCache, directory=str(HERE))
# The page embeds the deployment's code and config.
with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Map served at {url} (Ctrl+C to stop)")
    if args.open:
        webbrowser.open(url)
    server.serve_forever()
