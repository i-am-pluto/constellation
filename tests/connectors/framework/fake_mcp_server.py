"""Tiny local fake MCP server (127.0.0.1) speaking JSON-RPC over JSON or SSE."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


class FakeMcp:
    def __init__(self, sse: bool = False, session_id: str | None = None, fail_429: int = 0,
                 status: int | None = None):
        self.sse, self.session_id, self.fail_429, self.status = sse, session_id, fail_429, status
        self.requests: list[dict] = []  # method, auth, session

        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"method": body.get("method"), "auth": self.headers.get("Authorization"),
                                       "session": self.headers.get("Mcp-Session-Id")})
                if outer.status:
                    self.send_response(outer.status); self.send_header("Content-Length", "0"); self.end_headers()
                    return
                if outer.fail_429 > 0 and body.get("method") == "tools/call":
                    outer.fail_429 -= 1
                    self.send_response(429); self.send_header("Retry-After", "0")
                    self.send_header("Content-Length", "0"); self.end_headers()
                    return
                m = body.get("method")
                if m == "notifications/initialized":
                    self.send_response(202); self.send_header("Content-Length", "0"); self.end_headers()
                    return
                if m == "initialize":
                    res = {"protocolVersion": "2025-03-26", "capabilities": {}}
                else:
                    res = {"content": [{"type": "text", "text": "pong:" + json.dumps(body["params"]["arguments"])}]}
                payload = json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": res})
                if outer.sse:
                    out, ctype = f"event: message\ndata: {payload}\n\n".encode(), "text/event-stream"
                else:
                    out, ctype = payload.encode(), "application/json"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                if outer.session_id and m == "initialize":
                    self.send_header("Mcp-Session-Id", outer.session_id)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        self.httpd = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/mcp"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()
