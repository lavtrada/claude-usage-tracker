"""WSGI entry point (Vercel runs this; server/server.py runs it locally)."""
import json
import threading
from urllib.parse import parse_qs

from usage_tracker import core

_lock = threading.Lock()  # a single DB connection is shared within one process

STATUS = {200: "200 OK", 400: "400 Bad Request", 401: "401 Unauthorized",
          404: "404 Not Found", 405: "405 Method Not Allowed",
          413: "413 Payload Too Large", 500: "500 Internal Server Error"}


def app(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET")
    path = environ.get("PATH_INFO") or "/"
    query = parse_qs(environ.get("QUERY_STRING", ""))
    headers = {k[5:].replace("_", "-").lower(): v for k, v in environ.items()
               if k.startswith("HTTP_")}
    body = b""
    if method == "POST":
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if 0 < length <= core.MAX_BODY:
            body = environ["wsgi.input"].read(length)
        elif length > core.MAX_BODY:
            body = b"x" * (core.MAX_BODY + 1)  # signals "too large" without reading it
    try:
        with _lock:
            status, payload, ctype = core.handle(method, path, query, headers, body)
    except Exception as e:  # report, don't crash the worker
        status, payload, ctype = 500, {"error": "server error: %s" % type(e).__name__}, None
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    start_response(STATUS.get(status, "%d Error" % status), [
        ("Content-Type", ctype or "application/json"),
        ("Content-Length", str(len(data))),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
    ])
    return [data]
