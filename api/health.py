from http.server import BaseHTTPRequestHandler
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _lib import send


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        send(self, 200, {"ok": True})
