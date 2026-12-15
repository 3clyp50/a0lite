"""ACP and pipe clients against real CLI processes and a local model."""


import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ENTRY = Path(__file__).resolve().parent.parent / "a0lite" / "__main__.py"


class Model(BaseHTTPRequestHandler):
    """Calls the terminal first, then says which model it is and what the terminal wrote. One asked to wait never answers."""

    waiting = threading.Event()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = body["messages"][-1]
        if last["content"] == "wait":
            return self.waiting.wait(30)
        if "correction" in last["content"]:
            last = body["messages"][-2]
        command = "echo $A0LITE_SESSION in $PWD $TEST_SCOPE"
        if last["content"] == "/literal\ntext":
            command = 'for i in {1..100}; do test -f "$HOME/steered" && break; sleep .05; done; ' + command
        call = {"index": 0, "id": "c1", "function": {"name": "terminal", "arguments": json.dumps({"command": command})}}
        deltas = [{"content": body["model"] + ": " + last["content"].strip()}] if last["role"] == "tool" else [{"content": "On it."}, {"tool_calls": [call]}]
        self.send_response(200)
        self.end_headers()
        self.wfile.write("".join(f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\n" for delta in deltas).encode())

    def log_message(self, *args):
        pass


class AcpTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(Model.waiting.set)
        self.config = self.home / ".a0lite/config/.a0lite/config.json"
        self.config.parent.mkdir(parents=True)
        self.settings = {"provider": "test", "model": "users", "providers": {"test": {"url": f"http://127.0.0.1:{server.server_port}", "key": ""}}}
        self.config.write_text(json.dumps(self.settings))
        (self.home / "work").mkdir()
        self.config.with_name(".env").write_text("TEST_SCOPE=global")
        local = self.home / ".a0lite/config" / str(self.home / "work").lstrip("/") / ".a0lite"
        local.mkdir(parents=True)
        (local / ".env").write_text("TEST_SCOPE=local")
        self.sent = 0

    def client(self, *args) -> subprocess.Popen:
        environment = {**os.environ, "HOME": str(self.home), "A0LITE_HOME": str(self.home / ".a0lite")}
        environment.pop("A0LITE_SESSION", None)
        environment.pop("TEST_SCOPE", None)
        agent = subprocess.Popen([sys.executable, str(ENTRY), *(args or ["acp"])], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=environment, text=True)
        self.addCleanup(agent.wait)
        self.addCleanup(agent.stdout.close)
        self.addCleanup(agent.stdin.close)
        return agent

    def send(self, agent: subprocess.Popen, method: str, **params) -> int:
        self.sent += 1
        agent.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.sent, "method": method, "params": params}) + "\n")
        agent.stdin.flush()
        return self.sent

    def answer(self, agent: subprocess.Popen, id: int) -> tuple[dict, list[dict]]:
        """The answer to a request, and the session updates that came ahead of it. Every line the agent writes is protocol."""
        updates = []
        while (message := json.loads(agent.stdout.readline())).get("id") != id:
            updates.append(message["params"])
        return message, updates

    def ask(self, agent: subprocess.Popen, method: str, **params) -> dict:
        return self.answer(agent, self.send(agent, method, **params))[0]

    def test_pipe_steers_and_resumes(self):
        def request(**fields):
            agent.stdin.write(json.dumps(fields) + "\n")
            agent.stdin.flush()
            self.assertEqual(read()["code"], 0)

        def read():
            return json.loads(agent.stdout.readline())

        agent = self.client("--isolated", '--config={"model":"child"}', "pipe")
        chat = read()["session"]
        request(command="/reasoning high")
        request(message="/literal\ntext")
        self.assertEqual(read(), {"delta": "On it."})
        self.assertEqual(read(), {"assistant": "On it."})
        self.assertIn("tool", read())
        request(command="/message correction")
        (self.home / "steered").touch()
        while not (event := read()).get("done"):
            self.assertNotIn("error", event)
            if "assistant" in event:
                final = event["assistant"]
        self.assertIn("child: " + chat, final)
        self.assertEqual(agent.wait(5), 0)
        folder = self.home / ".a0lite/chats" / chat
        history = [json.loads(line) for line in (folder / "messages.jsonl").read_text().splitlines()]
        self.assertEqual(history[1]["content"], "/literal\ntext")
        self.assertIn("correction", history[4]["content"])
        self.assertEqual(json.loads(self.config.read_text()), self.settings)
        agent = self.client("--isolated", "resume", chat, "pipe")
        self.assertEqual(read()["session"], chat)
        request(message="wait")
        request(command="/stop")
        self.assertEqual(read(), {"error": "Interrupted"})
        self.assertEqual(agent.wait(5), 0)

    def test_isolated_message_runs_in_a_child_session(self):
        env = dict(os.environ, HOME=str(self.home), A0LITE_HOME=str(self.home / ".a0lite"), A0LITE_SESSION="parent")
        env.pop("TEST_SCOPE", None)
        result = subprocess.run([sys.executable, ENTRY, "--isolated", '--config={"model":"child"}', "message", "go"],
                                cwd=self.home, env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        chat, = (self.home / ".a0lite/chats").iterdir()
        self.assertIn(f"child: {chat.name} in {self.home} global", result.stdout)
        self.assertEqual(json.loads(self.config.read_text()), self.settings)

    def test_sessions_run_side_by_side_each_with_its_own_saved_model(self):
        agent = self.client()
        self.assertEqual(self.ask(agent, "initialize", protocolVersion=1)["result"]["agentCapabilities"]["sessionCapabilities"], {"resume": {}})
        one, two = (self.ask(agent, "session/new", cwd=str(self.home / folder), mcpServers=[])["result"] for folder in ("work", ""))
        self.assertEqual((one["configOptions"][0]["category"], one["configOptions"][0]["currentValue"]), ("model", "test/users"))
        one, two = one["sessionId"], two["sessionId"]
        self.assertEqual(self.client("sessions").communicate()[0].split(), sorted([one, two]))
        changed = self.ask(agent, "session/set_config_option", sessionId=one, configId="model", value="test/org/other")
        self.assertEqual(changed["result"]["configOptions"][0]["currentValue"], "test/org/other")
        self.assertIn("<provider>/<model id>", self.ask(agent, "session/set_config_option", sessionId=one, configId="model", value="nobody/x")["error"]["message"])

        held = self.send(agent, "session/prompt", sessionId=two, prompt=[{"type": "text", "text": "wait"}])  # is answered while the other runs
        done, updates = self.answer(agent, self.send(agent, "session/prompt", sessionId=one, prompt=[{"type": "text", "text": "go"}]))
        self.assertEqual((done["result"], {update["sessionId"] for update in updates}), ({"stopReason": "end_turn"}, {one}))
        kinds = [update["update"]["sessionUpdate"] for update in updates]
        self.assertEqual(kinds, ["agent_message_chunk", "tool_call", "tool_call_update", "agent_message_chunk"])
        self.assertEqual((updates[1]["update"]["status"], updates[2]["update"]["status"]), ("in_progress", "completed"))
        self.assertEqual(updates[3]["update"]["content"]["text"], f"org/other: {one} in {self.home / 'work'} local")
        agent.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": two}}) + "\n")
        agent.stdin.flush()
        self.assertEqual(self.answer(agent, held)[0]["result"], {"stopReason": "cancelled"})

        said, updates = self.answer(agent, self.send(agent, "session/prompt", sessionId=one, prompt=[{"type": "text", "text": "/model"}]))
        self.assertEqual((said["result"]["stopReason"], updates[0]["update"]["content"]["text"]), ("end_turn", "org/other\n"))  # a command answers
        self.assertEqual(self.ask(agent, "session/prompt", sessionId=one, prompt=[{"type": "text", "text": "/nope"}])["error"]["message"], "Unknown command: /nope")
        for command in ("/clear", f"/resume {one}"):
            self.assertIn("ACP session", self.ask(agent, "session/prompt", sessionId=one, prompt=[{"type": "text", "text": command}])["error"]["message"])
        self.assertIn("No session", self.ask(agent, "session/prompt", sessionId="nobody", prompt=[])["error"]["message"])
        self.assertEqual(json.loads(self.config.read_text()), self.settings)  # what the client set was the session's alone
        agent.stdin.close()
        self.assertEqual(agent.wait(), 0)
        self.assertEqual(self.client("sessions").communicate()[0].strip(), "No running sessions")  # the workers went with it

        agent = self.client()  # another one goes on with the chat
        self.assertEqual(self.ask(agent, "session/resume", sessionId=one, cwd=str(self.home / "work"), mcpServers=[])["result"]["sessionId"], one)
        done, updates = self.answer(agent, self.send(agent, "session/prompt", sessionId=one, prompt=[{"type": "text", "text": "go"}]))
        self.assertEqual(updates[-1]["update"]["content"]["text"], f"org/other: {one} in {self.home / 'work'} local")
        messages = (self.home / ".a0lite/chats" / one / "messages.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(line)["role"] for line in messages], ["system", *["user", "assistant", "tool", "assistant"] * 2])


if __name__ == "__main__":
    unittest.main()
