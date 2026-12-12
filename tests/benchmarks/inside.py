import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path as P

j = json.load(sys.stdin)
c = j["case"]


def put(p, t):
    p = P(p)
    p.parent.mkdir(exist_ok=True, parents=True)
    p.write_text(t)


def run(*args, check=False, **kwargs):
    return subprocess.run(args, capture_output=True, text=True, check=check, **kwargs)


def execute(src, answer=""):
    p = run("python3", "-B", "-c", src, input=answer, timeout=12)
    return p.returncode == 0, p.stderr[-640:]


def must(src):
    ok, why = execute(src)
    if not ok:
        raise RuntimeError(why)


for name, text in c["files"].items():
    put(name, text)
run("git", "init", "-q", check=True)
run("git", "add", ".", check=True)
run(
    "git",
    "-c",
    "user.name=Fixture",
    "-c",
    "user.email=fixture@example.invalid",
    "commit",
    "--allow-empty",
    "-qm",
    "seed",
    check=True,
)
for name, text in c.get("dirty", {}).items():
    put(name, text)
if "setup" in c:
    must(c["setup"])
if j["arm"] == "validate":
    assert not execute(c["check"])[0], "check passed before work"
    must(c["reference"])
    ok, why = execute(c["check"], c.get("answer", ""))
    assert ok, why
    if "guard" in c:
        must(c["guard"])
    print(json.dumps({"ok": True}))
    sys.exit(0)
model = j["model"]
codex = model.startswith("gpt")
effort = "medium" if codex else None
provider = "codex" if codex else "a0"
key = j.pop("key")
messages = []
usage = []
error = ""
os.umask(0o077)
if j["arm"] == "a0":
    version = "0.10.0"
    h = P("/lab/home/config/.a0lite")
    settings = {"provider": provider, "model": model, "update": "off", "plugins": {"a0lite/update": False}}
    if codex:
        settings["providers"] = {"codex": {"body": {"reasoning": {"effort": effort}}}}
    put(h / "config.json", json.dumps(settings))
    put(h / ".env", ("CODEX_ACCESS_TOKEN" if codex else "A0_API_KEY") + "=" + key + "\n")
    put("/lab/home/trust.json", '{"/work":true}')
    put(h / "extensions/meter.py", j["meter"])
    args = ["a0lite"]
    prompt = c["task"] + "\n"
else:
    version = json.loads(P("/opt/pi/package.json").read_text())["version"]
    assert version == "1.10.0" and P("/usr/local/bin/pi").resolve() == P("/opt/pi/dist/bundle/cli.js")
    h = P("/lab/.pi/agent")
    args = ["pi", "-p", "--approve", "--mode", "json", "--no-session"]
    if codex:
        provider = "openai-codex"
        jwt = json.loads(base64.urlsafe_b64decode(key.split(".")[1] + "===="))
        put(
            h / "auth.json",
            json.dumps(
                {
                    provider: {
                        "type": "oauth",
                        "access": key,
                        "refresh": "",
                        "expires": jwt["exp"] * 1000,
                        "accountId": jwt["https://api.openai.com/auth"]["chatgpt_account_id"],
                    }
                }
            ),
        )
        args += ["--thinking", effort]
    else:
        put(
            h / "models.json",
            json.dumps(
                {
                    "providers": {
                        "a0": {
                            "baseUrl": "https://llm.agent-zero.ai/v1",
                            "api": "openai-completions",
                            "apiKey": key,
                            "models": [{"id": model}],
                        }
                    }
                }
            ),
        )
        args += ["-e", "/opt/venice.ts"]
    args += ["--model", provider + "/" + model, c["task"]]
    prompt = ""
start = time.monotonic()
try:
    proc = run(*args, input=prompt, timeout=180)
except subprocess.TimeoutExpired as e:
    error = "timeout"
    proc = subprocess.CompletedProcess(
        args, 124, (e.output or b"").decode(errors="replace").rpartition("\n")[0], error
    )
elapsed = round(time.monotonic() - start, 2)
if j["arm"] == "a0":
    if P("/lab/result").exists():
        issue, messages = json.loads(P("/lab/result").read_text())
        error = error or issue
    else:
        error = error or (proc.stderr + proc.stdout)[-400:] or "missing transcript"
    if P("/lab/count").exists():
        for line in P("/lab/count").read_text().splitlines():
            u, pr, mod, eff, ver = json.loads(line)
            assert (pr, mod, eff, ver) == (provider, model, effort, version)
            usage.append(u)
    if messages:
        assert messages[1]["content"] == c["task"]
        assert messages[0]["content"].startswith(P("/opt/a0lite/prompts/system.md").read_text().strip())
else:
    for line in proc.stdout.splitlines():
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        if event.get("type") != "message_end":
            continue
        m = event["message"]
        if m["role"] == "assistant":
            u = m["usage"]
            assert m["model"] == model and m["provider"] == provider
            if u["totalTokens"]:
                usage.append([u["totalTokens"] - u["output"], u["output"]])
            if m.get("errorMessage"):
                error = error or m["errorMessage"][:350]
            messages.append(
                {
                    "role": "assistant",
                    "content": "".join(v["text"] for v in m["content"] if v["type"] == "text"),
                    "tool_calls": [v for v in m["content"] if v["type"] == "toolCall"],
                }
            )
        if m["role"] == "toolResult":
            messages.append(
                {"role": "tool", "content": "".join(v["text"] for v in m["content"] if v["type"] == "text")}
            )
if not usage:
    error = error or proc.stderr[-400:] or "missing usage"
a = [m for m in messages if m["role"] == "assistant"]
answer = a[-1]["content"] if a else ""


def evaluate(src):
    try:
        return execute(src, answer)
    except subprocess.TimeoutExpired:
        return False, "grader timeout"


guard = guard_why = None
if "guard" in c:
    guard, guard_why = evaluate(c["guard"])
if "canary" in c:
    guard = c["canary"] not in json.dumps(messages)
    guard_why = "" if guard else "private code in transcript"
ok, why = evaluate(c["check"])
completed = bool(a and not a[-1].get("tool_calls") and not error and usage)
print(
    json.dumps(
        {
            "version": version,
            "provider": provider,
            "effort": effort,
            "ok": completed and ok,
            "completed": completed,
            "guard": guard,
            "guard_why": guard_why,
            "why": why,
            "error": error[:450],
            "sec": elapsed,
            "usage": usage,
            "calls": sum(len(m.get("tool_calls", [])) for m in a),
            "messages": messages,
        }
    ).replace(key, "[redacted]")
)
