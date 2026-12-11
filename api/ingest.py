from http.server import BaseHTTPRequestHandler
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _lib import handle_ingest, send


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        handle_ingest(self)

    def do_GET(self):
        send(self, 405, {"error": "use POST"})
