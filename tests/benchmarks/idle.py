"""Measure Linux terminal RAM before, during and after a task. Requires Codex and Claude logins."""

import base64
import json
import os
import pty
import re
import select
import statistics
import subprocess
import termios
import time
import tty
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from workcases import cases


def settings(app):
    home = Path.home()
    if app == "claude":
        auth = json.loads((home / ".claude/.credentials.json").read_text())["claudeAiOauth"]
        auth.pop("refreshToken", None)
        assert auth["expiresAt"] > (time.time() + 300) * 1000
        return {
            ".claude/.credentials.json": {"claudeAiOauth": auth},
            ".claude.json": {
                "hasCompletedOnboarding": True,
                "theme": "dark",
                "projects": {"/work": {"hasTrustDialogAccepted": True}},
            },
        }
    auth = json.loads((home / ".codex/auth.json").read_text())
    tokens = auth["tokens"]
    tokens["refresh_token"] = ""
    access = tokens["access_token"]
    expiry = json.loads(base64.urlsafe_b64decode(access.split(".")[1] + "===="))["exp"]
    assert expiry > time.time() + 300
    if app == "codex":
        return {
            ".codex/auth.json": {
                "auth_mode": auth["auth_mode"],
                "tokens": tokens,
                "last_refresh": auth["last_refresh"],
            },
            ".codex/config.toml": '[projects."/work"]\ntrust_level = "trusted"\n',
        }
    if app == "pi":
        login = {
            "type": "oauth",
            "access": access,
            "refresh": "",
            "expires": expiry * 1000,
            "accountId": tokens["account_id"],
        }
        return {
            ".pi/agent/auth.json": {"openai-codex": login},
            ".pi/agent/settings.json": {
                "defaultProvider": "openai-codex",
                "defaultModel": "gpt-6.3-astra",
                "lastChangelogVersion": "1.10.0",
            },
        }
    return {
        ".a0lite/config/.a0lite/.env": "CODEX_ACCESS_TOKEN=" + access + "\n",
        ".a0lite/config/.a0lite/config.json": {"provider": "codex", "model": "gpt-6.3-astra"},
    }


def docker(*args, data=None):
    return subprocess.check_output(["docker", *args], input=data, text=True).strip()


def terminal(fd, seconds, until=None):
    end = time.monotonic() + seconds
    text = b""
    while time.monotonic() < end:
        if not select.select([fd], [], [], 0.1)[0]:
            continue
        chunk = os.read(fd, 65536)
        if not chunk:
            raise RuntimeError("Terminal exited early")
        text += chunk
        if b"\x1b[6n" in chunk:
            os.write(fd, b"\x1b[1;1R")
        if b"\x1b[c" in chunk:
            os.write(fd, b"\x1b[?1;2c")
        if until:
            plain = re.sub(rb"\x1b\[[0-?]*[ -/]*[@-~]", b"", text)
            compact = b"".join(plain.split())
            if until in compact:
                return
            if b"Wouldyouliketorunthefollowingcommand?" in compact and b"Pressenter" in compact:
                # Codex may need approval to read the fixtures inside nested Docker.
                print("".join(chr(c) for c in plain[-900:] if 32 <= c < 127))
                if input("Approve this command once? [y/N] ").strip().lower() != "y":
                    raise RuntimeError("Command declined")
                os.write(fd, b"\r")
                text = b""
    if until:
        raise RuntimeError("Expected text missing from terminal")
    return text


# Sum proportional memory once per process, starting at the CLI (PID 1).
SAMPLE = """walk() {
  grep -s '^Pss:' /proc/$1/smaps_rollup
  for pid in $(cat /proc/$1/task/*/children 2>/dev/null); do walk "$pid"; done
}; walk 1 | awk '{sum += $2} END {print sum/1024}'"""


def samples(container, fd):
    values = []
    for _ in range(5):
        values.append(float(docker("exec", container, "sh", "-c", SAMPLE)))
        terminal(fd, 1)
    assert min(values) > 0
    return statistics.median(values)


def during(container, fd, answer):
    # Sampling runs outside the CLI tree until we send a newline.
    loop = f"while ! read -r -t 0.1; do {SAMPLE}; done"
    with subprocess.Popen(
        ["docker", "exec", "-i", container, "bash", "-c", loop],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as monitor:
        try:
            os.write(fd, b"\r")
            terminal(fd, 120, answer.replace(" ", "").encode())
        finally:
            output, _ = monitor.communicate("\n", timeout=5)
        values = list(map(float, output.split()))
        assert monitor.returncode == 0 and min(values) > 0
        return max(values)


def measure(app):
    task = next(c for c in cases if c["id"] == "printbid")
    config = settings(app)
    cmd = f"stty rows 32 cols 120; until test -f /tmp/ready; do sleep .1; done; exec {app}"
    container = docker("run", "-dit", "--pull=never", "a0lite-bench:fresh", "sh", "-ec", cmd)
    fd, slave = pty.openpty()
    termios.tcsetwinsize(slave, (32, 120))
    tty.setraw(slave)
    client = subprocess.Popen(
        ["docker", "attach", "--sig-proxy=false", container], stdin=slave, stdout=slave, stderr=slave
    )
    try:
        for path, content in {**config, **task["files"]}.items():
            folder = "$HOME" if path in config else "/work"
            put = f'cd "{folder}" && umask 077 && mkdir -p {Path(path).parent} && cat > {path}'
            data = content if isinstance(content, str) else json.dumps(content)
            docker("exec", "-i", container, "sh", "-ec", put, data=data)
        docker("exec", container, "touch", "/tmp/ready")
        welcome = terminal(fd, 30)
        marker = {"codex": b"Ask Codex", "pi": b"gpt-6.3-astra", "a0lite": b"/work", "claude": b"auto mode"}
        assert marker[app] in welcome, f"{app} did not reach its prompt"
        before = samples(container, fd)
        print(app, "ready", before, flush=True)
        os.write(fd, b"\x1b[200~" + task["task"].encode() + b"\x1b[201~")
        terminal(fd, 0.6)
        peak = during(container, fd, task["answer"])
        print(app, "peak", peak, flush=True)
        terminal(fd, 30)
        after = samples(container, fd)
        print(app, "after", after, flush=True)
        return before, peak, after
    finally:
        docker("rm", "-f", container)
        os.close(fd)
        os.close(slave)
        client.wait(timeout=10)


if __name__ == "__main__":
    apps = ("a0lite", "pi", "claude", "codex")
    with ThreadPoolExecutor(4) as pool:
        trials = [list(pool.map(measure, apps)) for _ in range(3)]
    for app, runs in zip(apps, zip(*trials)):
        print(app, *(round(statistics.median(series)) for series in zip(*runs)), "MiB")
