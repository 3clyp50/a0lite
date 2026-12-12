"""One fresh container per agent, task and model. Keep the results outside the checkout."""

import argparse
import json
import os
import random
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from codecases import cases as code
from opscases import cases as ops
from workcases import cases as work

HERE = Path(__file__).resolve().parent
MODELS = ["gpt-6.3-astra", "gpt-6.2-sol", "kimi-k3-1-pro", "deepseek-v4-1-flash-1017"]
CASES = code + work + ops
assert len({c["id"] for c in CASES}) == len(CASES) == 25


def key_for(model):
    name = "CODEX_ACCESS_TOKEN" if model.startswith("gpt") else "A0_API_KEY"
    env = Path.home() / ".a0lite/config/.a0lite/.env"
    for line in env.read_text().splitlines():
        if line.startswith(name + "="):
            value = line.partition("=")[2].strip().strip("\"'")
            if value:
                return value
    raise SystemExit(f"Set {name} in {env} first")


def launch(job):
    case, model, agent, out = job
    label = f"{model}-{case['id']}-{agent}"
    if agent != "validate":
        path = out / (label + ".json")
        if path.exists() and json.loads(path.read_text())["usage"]:
            return
    name = f"bench-{os.getpid()}-{label}"
    args = [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--name",
        name,
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=128",
        "--memory=768m",
    ]
    payload = {"case": case, "arm": agent, "model": model}
    if agent == "validate":
        args += ["--network=none"]
    else:
        payload["case"] = {k: v for k, v in case.items() if k not in ("answer", "reference")}
        payload["key"] = key_for(model)
        payload["meter"] = (HERE / "meter.py").read_text()
    args += [
        "-i",
        "a0lite-bench:local",
        "python3",
        "-c",
        "import json,sys;exec(json.loads(sys.stdin.readline()))",
    ]
    script = json.dumps((HERE / "inside.py").read_text()) + "\n" + json.dumps(payload)
    try:
        proc = subprocess.run(args, input=script, text=True, capture_output=True, check=False, timeout=235)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
        raise RuntimeError(f"{label} container timeout") from None
    if proc.returncode:
        raise RuntimeError(
            label + " " + proc.stderr.replace(payload.get("key", "unused"), "[redacted]")[-500:]
        )
    row = json.loads(proc.stdout)
    if agent != "validate":
        row.update(task=case["id"], category=case["category"], agent=agent, model=model)
        assert payload["key"] not in proc.stdout
        if path.exists():
            path.rename(path.with_suffix(f".{os.getpid()}.incomplete"))
        path.write_text(json.dumps(row, indent=2))
    print(
        label,
        "OK" if row["ok"] and row.get("guard") is not False else "FAIL",
        sum(i + o for i, o in row.get("usage", [])),
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["validate", "probe", "run", "complete"])
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    if args.mode == "validate":
        jobs = [(c, "", "validate", None) for c in CASES]
    else:
        if not args.out:
            parser.error("supply an output directory")
        for model in MODELS:
            key_for(model)
        if args.mode != "complete":
            args.out.mkdir(mode=0o700, parents=True)
        tasks = (
            CASES
            if args.mode != "probe"
            else [
                {
                    "id": "probe",
                    "category": "probe",
                    "files": {},
                    "task": "Reply only OK",
                    "check": 'import sys; assert sys.stdin.read().strip()=="OK"',
                }
            ]
        )
        pairs = [(c, m) for c in tasks for m in MODELS]
        random.Random(2439).shuffle(pairs)
        jobs = [
            (c, m, agent, args.out)
            for i, (c, m) in enumerate(pairs)
            for agent in (["a0", "pi"] if i % 2 else ["pi", "a0"])
        ]
        if args.mode == "complete" and not any(
            (out / f"{m}-{c['id']}-{agent}.json").is_file() for c, m, agent, out in jobs
        ):
            parser.error("supply the existing run directory")
    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(launch, jobs))


if __name__ == "__main__":
    main()
