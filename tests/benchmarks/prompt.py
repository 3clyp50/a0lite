"""Capture both first requests inside the offline task container."""

import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

model = "deepseek-v4-1-flash-1017"
requests = []


class Capture(BaseHTTPRequestHandler):
    def do_POST(self):
        requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(
            b'data: {"choices":[{"index":0,"delta":{"content":"OK"},"finish_reason":"stop"}]}\n\n'
            b'data: [DONE]\n\n'
        )


def configure(path, settings):
    file = Path("/lab") / path
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("x") as out:
        json.dump(settings, out)


with HTTPServer(("127.0.0.1", 0), Capture) as server:
    url = f"http://127.0.0.1:{server.server_port}/v1"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    configure("home/trust.json", {"/work": True})
    configure(
        "home/config/.a0lite/config.json",
        {
            "provider": "a0",
            "model": model,
            "providers": {"a0": {"url": url, "key": "offline"}},
            "plugins": {"a0lite/update": False},
        },
    )
    pi = {"api": "openai-completions", "baseUrl": url, "apiKey": "offline", "models": [{"id": model}]}
    configure(".pi/agent/models.json", {"providers": {"a0": pi}})
    cli = ["pi", "-p", "--approve", "--no-session", "-e", "/opt/venice.ts", "--model", "a0/" + model]
    for args in (["a0lite"], cli):
        subprocess.run(args, input=b"Hi\n", stdout=subprocess.DEVNULL, check=True, timeout=15)
    server.shutdown()

for name, request, count in zip(("A0 Lite", "Pi"), requests, (1, 4), strict=True):
    system, user = request["messages"]
    assert request["model"] == model and system["role"] == "system" and user["role"] == "user"
    assert len(request["tools"]) == count
    tools = json.dumps(request["tools"], ensure_ascii=False, separators=(",", ":"))
    print(json.dumps([name, system["content"], tools]))
