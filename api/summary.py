from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _lib import handle_summary


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        handle_summary(self, parse_qs(urlparse(self.path).query))
