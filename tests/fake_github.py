"""A tiny stand-in for api.github.com so tests need no internet."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

STATE = {"issues": [], "calls": [], "token": "ghp_" + "a" * 30}


class H(BaseHTTPRequestHandler):
    def reply(self, code, data=None):
        self.send_response(code); self.end_headers()
        self.wfile.write(json.dumps(data if data is not None else {}).encode())

    def route(self, method):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        path = self.path.split("?")[0]
        STATE["calls"].append((method, path, body, self.headers.get("Authorization")))
        if path == "/user":
            ok = self.headers.get("Authorization") == "Bearer " + STATE["token"]
            return self.reply(200, {"login": "octo", "id": 7}) if ok else self.reply(401)
        if path == "/repos/octo/demo" and method == "GET":
            return self.reply(200, {"full_name": "octo/demo"})
        if path == "/repos/octo/missing":
            return self.reply(404)
        if path == "/repos/octo/demo/issues" and method == "GET":
            return self.reply(200, STATE["issues"])
        if path == "/repos/octo/demo/hooks":
            return self.reply(201, {"id": 99})
        if path.endswith("/labels") and "/issues/" not in path:
            return self.reply(201)
        return self.reply(200, {})

    do_GET = lambda s: s.route("GET")
    do_POST = lambda s: s.route("POST")
    do_DELETE = lambda s: s.route("DELETE")
    def log_message(self, *a): pass


def start():
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
