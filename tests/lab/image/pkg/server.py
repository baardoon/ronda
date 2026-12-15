"""Service of the test hosts. Reports the versions it loaded when it started."""
import ctypes
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

lib = ctypes.CDLL("/usr/lib/lab/liblab.so")
lib.lab_version.restype = ctypes.c_char_p
with open("/usr/lib/lab/VERSION") as f:
    APP = f.read().strip()
LIB = lib.lab_version().decode()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        # The broken host: the service runs, but v2 never becomes healthy.
        broken = APP == "2.0" and os.path.exists("/etc/lab-app.reject-v2")
        body = json.dumps({"app": APP, "lib": LIB, "healthy": not broken}).encode()
        self.send_response(503 if broken else 200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


HTTPServer(("127.0.0.1", 8080), Handler).serve_forever()
