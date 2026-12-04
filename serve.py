"""Tiny static server for the built app. `python3 serve.py [port]` then open the URL.

Uses an explicit directory rather than the process working directory, so it behaves
the same however it is launched.
"""
import functools, http.server, os, sys

APP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8777

handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=APP_DIR)
print("Serving %s at http://localhost:%d/index.html" % (APP_DIR, PORT), flush=True)
http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler).serve_forever()
