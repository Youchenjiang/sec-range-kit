#!/usr/bin/env python3
"""Resumable parallel parameter sweep for a local simulator, game server or solver.

Edit CONFIG below (or pass a JSON file with the same keys), then:  python3 sweep.py [config.json]

Each combination of ``grid`` is one run of ``command``. Placeholders: ``{name}``, ``{port}``
(one per worker, so local servers do not collide) and every grid key. ``result`` is a regex whose
named groups become CSV columns; ``win`` is a regex that marks success. A rerun skips the names
already in the CSV, so it is safe to stop and start again. Point it at local targets only.
``command`` runs in your shell: never run a config file somebody else wrote without reading it.
Standard library only; ``python3 sweep.py --self-test`` checks it.
"""
import csv
import itertools
import json
import os
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading

CONFIG = {
    "command": "python3 sim.py --port {port} --row {row} --col {col}",
    "grid": {"row": [4, 5], "col": [6, 7, 8]},
    "result": r"RESULT time=(?P<time>[\d.]+)",
    "win": r"RESULT .*win=true",
    "workers": 2,
    "timeout": 900,
    "base_port": 19000,
    "out_dir": "sweep_out",
}


def jobs(grid):
    """Yield (name, params) for every combination; the name is stable across reruns."""
    keys = list(grid)
    for values in itertools.product(*(grid[k] for k in keys)):
        params = dict(zip(keys, values))
        yield "_".join(f"{k}{v}" for k, v in params.items()), params


RUNNING = set()  # shell processes of the runs in progress


def kill_tree(process):
    """End the shell and everything it started: a game server left behind would keep its port."""
    if os.name == "nt":
        # full path: Windows would look in the current folder first, which may hold untrusted challenge files
        taskkill = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        subprocess.run([taskkill, "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def run_command(command, handle, timeout):
    """Run through the shell and return the exit code; raises TimeoutExpired after ending the whole tree."""
    group = {} if os.name == "nt" else {"start_new_session": True}
    # the command line is the operator's own, from CONFIG or their config file
    with subprocess.Popen(command, shell=True, stdout=handle,  # NOSONAR  # skipcq: BAN-B602
                          stderr=subprocess.STDOUT, **group) as process:
        RUNNING.add(process)
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(process)
            raise
        finally:
            RUNNING.discard(process)


def run_one(cfg, name, params, port):
    """Run one combination, keep its full output and return the CSV row."""
    command = cfg["command"].format(name=name, port=port, **params)
    log = os.path.join(cfg["out_dir"], re.sub(r"[^\w.-]", "_", name) + ".txt")
    status = "ok"
    with open(log, "w", encoding="utf-8") as handle:
        try:
            code = run_command(command, handle, cfg["timeout"])
            if code:
                status = f"exit{code}"
        except subprocess.TimeoutExpired:
            status = "timeout"
    with open(log, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    matches = list(re.finditer(cfg["result"], text))
    if status == "ok" and not matches:
        status = "noresult"  # a broken run must not look like a lost one
    row = {"name": name, "status": status, "win": bool(re.search(cfg["win"], text))}
    row.update(matches[-1].groupdict() if matches else {})
    return row


def finished(table, fields):
    """Names of the runs already recorded as ok; creates the table when there is none."""
    if not os.path.exists(table):
        with open(table, "w", newline="", encoding="utf-8") as handle:
            csv.DictWriter(handle, fields).writeheader()
        return set()
    with open(table, newline="", encoding="utf-8") as handle:  # NOSONAR  # skipcq: PTC-W6004
        # Only finished runs are skipped; timeouts and crashes are tried again.
        return {row["name"] for row in csv.DictReader(handle) if row["status"] == "ok"}


def record(cfg, fields, row, wins):
    """Append one result and report what is worth seeing."""
    table = os.path.join(cfg["out_dir"], "results.csv")
    with open(table, "a", newline="", encoding="utf-8") as handle:  # NOSONAR  # skipcq: PTC-W6004
        csv.DictWriter(handle, fields).writerow(row)
    if row["win"]:
        wins.append(row["name"])
        with open(os.path.join(cfg["out_dir"], "WIN.txt"), "a", encoding="utf-8") as handle:
            handle.write(row["name"] + "\n")
        print("WIN", row["name"], flush=True)
    elif row["status"] != "ok":
        print(row["status"], row["name"], flush=True)


def run_threads(threads, pending):
    for thread in threads:
        thread.start()
    try:
        for thread in threads:
            thread.join()
    except KeyboardInterrupt:  # the runs are in their own sessions, so Ctrl+C does not reach them by itself
        while not pending.empty():
            pending.get_nowait()
        for process in RUNNING.copy():
            kill_tree(process)
        raise


def sweep(cfg):
    """Run all combinations not yet recorded. Returns (number run now, names that won)."""
    os.makedirs(cfg["out_dir"], exist_ok=True)
    fields = ["name", "status", "win", *re.compile(cfg["result"]).groupindex]
    done = finished(os.path.join(cfg["out_dir"], "results.csv"), fields)
    pending = queue.Queue()
    for job in jobs(cfg["grid"]):
        if job[0] not in done:
            pending.put(job)
    total, wins, lock = pending.qsize(), [], threading.Lock()
    print(f"{total} runs, {len(done)} already done", flush=True)

    def worker(index):
        while True:
            try:
                name, params = pending.get_nowait()
            except queue.Empty:
                return
            row = run_one(cfg, name, params, cfg["base_port"] + index)
            with lock:
                record(cfg, fields, row, wins)

    run_threads([threading.Thread(target=worker, args=(i,)) for i in range(cfg["workers"])], pending)
    return total, wins


def self_test():
    """Sweep a two-by-two toy grid, then check that a rerun has nothing left to do."""
    with tempfile.TemporaryDirectory() as folder:
        script = os.path.join(folder, "toy.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write("import sys\na, b = map(int, sys.argv[1:])\n"
                         "print(f'RESULT time={a * 10 + b} win={str(a == b == 2).lower()}')\n")
        cfg = dict(CONFIG, command=f'"{sys.executable}" "{script}" {{a}} {{b}}',
                   grid={"a": [1, 2], "b": [1, 2]}, out_dir=os.path.join(folder, "out"), timeout=60)
        first = sweep(cfg)
        second = sweep(cfg)
    if first != (4, ["a2_b2"]) or second != (0, []):
        raise AssertionError(f"sweep self-test failed: {first} {second}")
    print("sweep self-test OK")


if __name__ == "__main__":
    if {"-h", "--help"} & set(sys.argv[1:]):
        print(__doc__)
    elif "--self-test" in sys.argv[1:]:
        self_test()
    else:
        settings = dict(CONFIG)
        if len(sys.argv) > 1:
            with open(sys.argv[1], encoding="utf-8") as config_file:  # NOSONAR  # skipcq: PTC-W6004
                settings.update(json.load(config_file))
        sys.exit(0 if sweep(settings)[1] else 1)
