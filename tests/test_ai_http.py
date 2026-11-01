from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from jobscraper.ai import AIConfig, OpenAICompatibleClient


def test_http_roundtrip_and_auth_header():
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            seen["body"] = json.loads(self.rfile.read(length))
            seen["auth"] = self.headers.get("Authorization")
            payload = {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "results": [
                                        {
                                            "index": 1,
                                            "match": True,
                                            "reason": "Backend",
                                        }
                                    ]
                                }
                            )
                        }
                    }
                ]
            }
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = OpenAICompatibleClient(
            AIConfig(
                f"http://127.0.0.1:{server.server_port}/v1",
                "test-model",
                "Only backend jobs",
                api_key="secret",
            )
        )
        result = client.classify_batch([{"content": "Backend role"}])
        assert result[0].match
        assert result[0].reason == "Backend"
        assert "Only backend jobs" in seen["body"]["messages"][1]["content"]
        assert seen["auth"] == "Bearer secret"
        assert seen["body"]["temperature"] == 0
    finally:
        server.shutdown()
        server.server_close()
