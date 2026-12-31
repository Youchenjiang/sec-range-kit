"""The King of the Hill night watch: watching, the gate, upload limits and the sandboxed AI job (all stand-ins)."""
import datetime as dt
import http.server
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from _ps_parse import HAVE_PWSH, parse_failures  # noqa: E402

KOH = Path(__file__).resolve().parents[1] / "rangekit" / "ctf" / "workspace" / "tools" / "koh-night"
POSIX = os.name == "posix"  # koh_night locks with fcntl; night.ps1 runs it in Kali
T0 = dt.datetime(2030, 1, 5, 3, 0)


def load(name):
    spec = importlib.util.spec_from_file_location(name, KOH / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sandbox_works():
    if not (POSIX and shutil.which("bwrap")):
        return False
    probe = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--unshare-pid", "true"]
    return subprocess.run(probe, capture_output=True, check=False).returncode == 0


K = load("koh_night") if POSIX else None
SANDBOX = sandbox_works()


def minute(n):
    return T0 + dt.timedelta(minutes=n)


# fake engine: a bot file holds a number, the bigger number wins; "bad" makes the engine fail
ENGINE = """#!/usr/bin/env python3
import json, sys
a, b = (open(p).read().split()[0] for p in sys.argv[3:5])
if 'bad' in (a, b):
    sys.exit(1)
print(json.dumps({'result': {'players': [{'score': float(a)}, {'score': float(b)}]}}))
"""


class FilesTests(unittest.TestCase):
    def test_no_event_data_ships(self):
        for path in sorted(KOH.iterdir()):
            if not path.is_file():
                continue
            with self.subTest(file=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"(?i)\b202\d-\d\d-\d\d\b|C:\\Users|/home/\w")  # fixtures use 2030
                self.assertNotRegex(text, r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")

    def test_example_config_runs_the_night_unattended(self):
        cfg = json.loads((KOH / "config.example.json").read_text(encoding="utf-8"))
        self.assertTrue(cfg["auto_upload"])  # nobody is up to upload by hand
        self.assertEqual(set(cfg["night"]), {"from", "to"})
        for source in cfg["sources"] + [cfg["live"]]:
            for pattern in source.get("match", []) + source.get("ignore", []) + source.get("skip", []):
                re.compile(pattern)

    def test_night_script_is_ascii(self):
        self.assertTrue((KOH / "night.ps1").read_bytes().isascii())

    @unittest.skipUnless(HAVE_PWSH, "pwsh is required to parse scripts")
    def test_night_script_parses(self):
        failures, output = parse_failures([KOH / "night.ps1"])
        self.assertEqual(failures, 0, output)

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"), "night.ps1 runs in Windows PowerShell")
    def test_night_script_rings_when_kali_cannot_start(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "kali.ps1").write_text("throw 'wsl not found'\n", encoding="ascii")
            (Path(d) / "c.json").write_text("{}", encoding="ascii")
            argv = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(KOH / "night.ps1"),
                    "-Config", "c.json", "-Seconds", "0", "-Ticks", "3", "-SkipCheck", "-Quiet"]
            r = subprocess.run(argv, cwd=d, capture_output=True, text=True, timeout=120, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("RING", r.stdout)

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"), "night.ps1 runs in Windows PowerShell")
    def test_night_script_stays_silent_at_night(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "kali.ps1").write_text("throw 'wsl not found'\n", encoding="ascii")
            (Path(d) / "c.json").write_text('{"night": {"from": "00:00", "to": "24:00"}}', encoding="ascii")
            argv = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(KOH / "night.ps1"),
                    "-Config", "c.json", "-Seconds", "0", "-Ticks", "4", "-Quiet"]
            r = subprocess.run(argv, cwd=d, capture_output=True, text=True, timeout=120, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("check failed (4)", r.stdout)
        self.assertNotIn("RING", r.stdout)

    def test_ranks_reports_stale_snapshots_as_an_error(self):
        ranks = load("ranks")
        with tempfile.TemporaryDirectory() as d:
            snap = {"captured_at": T0.isoformat(), "game": {"ok": True, "ours": {"rank": 7}}}
            (Path(d) / "rank_1.json").write_text(json.dumps(snap), encoding="utf-8")
            self.assertEqual([r["rank"] for r in ranks.rows(d, "game", now=minute(10))], [7])
            later = minute(600)
            with self.assertRaises(RuntimeError):
                ranks.rows(d, "game", now=later)


@unittest.skipUnless(POSIX, "needs fcntl")
class WatchTests(unittest.TestCase):
    @staticmethod
    def run_feed(src, steps):
        st, out = K.new_state(), []
        for i, step in enumerate(steps):
            def fetch(_, step=step):
                if isinstance(step, Exception):
                    raise step
                return step
            out.append([e[1] for e in K.tick({"sources": [src]}, st, minute(40 * i), fetch)])
        return st, out

    def test_baseline_silent_then_change_rings(self):
        _, out = self.run_feed({"name": "r", "kind": "file"}, ["v1", "v1", "v2", "v2"])
        self.assertEqual(out, [[], [], ["rules"], []])

    def test_ignore_volatile_lines(self):
        _, out = self.run_feed({"name": "r", "kind": "file", "ignore": ["time"]}, ["a\ntime 1", "a\ntime 2"])
        self.assertEqual(out, [[], []])

    def test_match_only(self):
        src = {"name": "r", "kind": "file", "watch": "match", "match": ["patch"]}
        _, out = self.run_feed(src, ["x", "x\nhello", "x\nhello\nPatch #2"])
        self.assertEqual(out, [[], [], ["rules"]])

    def test_repeated_identical_line_is_new(self):
        src = {"name": "r", "kind": "file", "watch": "match", "match": ["patch"]}
        _, out = self.run_feed(src, ["patch", "patch\npatch"])
        self.assertEqual(out[1], ["rules"])

    def test_blind_source_rings_once(self):
        _, out = self.run_feed({"name": "r", "kind": "file"}, [OSError("x")] * 5)
        self.assertEqual(sum(out, []), ["blind"])

    def test_refused_rings_at_once_and_backs_off(self):
        st, src, calls = K.new_state(), {"name": "r", "kind": "http"}, []

        def fetch(_):
            calls.append(1)
            raise urllib.error.HTTPError("u", 403, "no", None, None)

        self.assertEqual([e[1] for e in K.tick({"sources": [src]}, st, minute(0), fetch)], ["blind"])
        for i in range(1, 29):
            K.tick({"sources": [src]}, st, minute(i), fetch)
        self.assertEqual(len(calls), 1)

    def test_credential_headers_do_not_follow_a_redirect(self):
        seen = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen[self.path] = self.headers.get("Authorization")
                self.send_response(302 if self.path == "/start" else 200)
                if self.path == "/start":
                    self.send_header("Location", f"http://127.0.0.1:{other.server_port}/other")
                self.end_headers()

            def log_message(self, *args):
                """Keep the server quiet."""

        first, other = (http.server.HTTPServer(("127.0.0.1", 0), Handler) for _ in range(2))
        for server in (first, other):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        os.environ["KOH_TEST_AUTH"] = "Token t"
        self.addCleanup(os.environ.pop, "KOH_TEST_AUTH")
        K.fetch({"kind": "http", "url": f"http://127.0.0.1:{first.server_port}/start",
                 "headers_from_env": {"Authorization": "KOH_TEST_AUTH"}}, ".")
        self.assertEqual(seen, {"/start": "Token t", "/other": None})

    def test_a_downloaded_zip_is_not_taken_for_the_engine(self):
        night = load("auto_night")
        with tempfile.TemporaryDirectory() as d:
            zipped = Path(d) / "src.zip"
            with zipfile.ZipFile(zipped, "w") as z:
                z.writestr("engine", "new")
            (Path(d) / "engine").write_text("old", encoding="utf-8")
            copy = f"import shutil,sys; shutil.copy({str(zipped)!r}, sys.argv[1] + '/engine.zip')"
            auto = {"fetch_cmd": [sys.executable, "-c", copy, "{out}"], "fetch_tries": 1}
            ctx = types.SimpleNamespace(cfg={"auto": auto}, base=d, read=lambda: {},
                                        engine=lambda _: os.path.join(d, "engine"))
            engine = night.fetch_new(ctx, os.path.join(d, "keep"))[1]
            self.assertEqual(os.path.basename(engine or ""), "engine")
            self.assertEqual(Path(engine).read_text(encoding="utf-8"), "new")

    def test_recovery_after_error_keeps_baseline(self):
        _, out = self.run_feed({"name": "r", "kind": "file"}, ["v1", OSError("x"), "v2"])
        self.assertEqual(out[2], ["rules"])

    def test_losing_streak_once_and_again_after_recovery(self):
        def rows(*won):
            return "\n".join(json.dumps({"round": i, "won": x, "played": 10}) for i, x in enumerate(won))

        steps = [rows(8), rows(8, 1), rows(8, 1, 1), rows(8, 1, 1, 0), rows(8, 1, 1, 0, 9), rows(8, 1, 1, 0, 9, 0, 0)]
        _, out = self.run_feed({"name": "m", "kind": "file", "type": "results"}, steps)
        self.assertEqual(out, [[], [], ["losing"], [], [], ["losing"]])

    def test_rank_drop(self):
        def rows(*ranks):
            return "\n".join(json.dumps({"round": i, "rank": x}) for i, x in enumerate(ranks))

        steps = [rows(20), rows(20, 24), rows(20, 24, 25), rows(20, 24, 25, 26), rows(20, 24, 25, 26, 31),
                 rows(20, 21), rows(20, 21, 26), ""]
        _, out = self.run_feed({"name": "m", "kind": "file", "type": "rank", "drop": 5}, steps)
        self.assertEqual(out, [[], [], ["losing"], [], ["losing"], [], ["losing"], []])

    def test_rings_until_ack(self):
        st, cfg = K.new_state(), {"sources": [], "alarm": {"repeat_minutes": 3, "max_rings": 4}}
        st["alarms"].append({"acked": None, "rings": 0, "last_ring": None})
        self.assertEqual([len(K.due(cfg, st, minute(i))) for i in range(8)], [1, 0, 0, 1, 0, 0, 1, 0])
        st["alarms"][0]["acked"] = "x"
        self.assertEqual(K.due(cfg, st, minute(60)), [])

    def test_nothing_rings_at_night_not_even_a_failure(self):
        cfg = {"sources": [{"name": "r", "kind": "file", "every_minutes": 0}], "alarm": {"max_rings": 1},
               "night": {"from": "23:00", "to": "08:00"}, "auto": {"agent_cmd": ["true"]}}
        st, rang = K.new_state(), []
        for i in range(0, 330, 10):  # 03:00 to 08:20
            K.tick(cfg, st, minute(i), lambda _, i=i: "v2" if i >= 30 else "v1")
            if i == 40:
                K.add_alarm(st, minute(i), "auto", "auto", "the AI failed", "")
            rang += [(i, x["level"]) for x in K.due(cfg, st, minute(i))]
        self.assertEqual(rang, [(300, "rules"), (300, "auto")])  # both wait for 08:00

    def test_only_our_live_patch_counts(self):
        cfg = {"sources": [{"name": "chat"}, {"name": "page", "always": True}],
               "live": {"match": ["patch.*releas"], "skip": ["scheduled"]}}
        self.assertTrue(K.matters(cfg, "chat", "patch 2 released"))
        self.assertFalse(K.matters(cfg, "chat", "patch 2 scheduled to release"))
        self.assertTrue(K.matters(cfg, "page", "any line"))

    def test_sandbox_hides_the_wsl_folder_only_where_there_is_one(self):
        for there in (True, False):
            with mock.patch.object(K.os.path, "isdir", return_value=there):
                argv = K.sandbox({}, "job", ["true"])[0]
            self.assertEqual("/run/WSL" in argv, there)

    def test_evening_alarm_goes_quiet_at_night(self):
        cfg = {"sources": [], "alarm": {}, "night": {"from": "23:00", "to": "08:00"}}
        st = K.new_state()
        st["alarms"].append({"acked": None, "rings": 1, "last_ring": None})
        self.assertEqual(K.due(cfg, st, minute(0)), [])
        self.assertEqual(len(K.due(cfg, st, minute(300))), 1)


@unittest.skipUnless(POSIX, "needs fcntl")
class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.w("engine", ENGINE)
        os.chmod(self.d + "/engine", stat.S_IRWXU)
        for i in range(10):
            self.w(f"pool{i}", str(10 * i + 5))
        for name, value in (("old.bot", "30"), ("new.bot", "80"), ("same.bot", "31"), ("crash.bot", "bad")):
            self.w(name, value)
        self.w("rules", "v1")
        self.w("up.py", 'import sys; open(sys.argv[1], "a").write("up\\n")')
        scores = [["result", "players", 0, "score"], ["result", "players", 1, "score"]]
        self.cfg = {"sources": [{"name": "rules", "kind": "file", "path": "rules", "every_minutes": 0}], "alarm": {},
                    "gate": {"engine": "engine", "argv": ["{engine}", "--seed", "{seed}", "{a}", "{b}"],
                             "pool": "pool*", "scores": scores, "seeds": 1},
                    "auto_upload": True, "upload_cmd": [sys.executable, "up.py", "uploaded"],
                    "current_bot": "old.bot", "max_uploads_per_day": 2}
        self.reconf()

    def tearDown(self):
        self.tmp.cleanup()

    def w(self, name, text):
        with open(os.path.join(self.d, name), "w") as f:
            f.write(text)

    def reconf(self, **changes):
        self.cfg.update(changes)
        self.w("c.json", json.dumps(self.cfg))

    def run_tool(self, script, *args):
        argv = [sys.executable, "-I", str(KOH / script), "-c", self.d + "/c.json", *args]
        return subprocess.run(argv, cwd=self.d, capture_output=True, text=True, check=False)

    def go(self, *args):
        return self.run_tool("koh_night.py", *args)

    def uploads(self):
        path = self.d + "/uploaded"
        if not os.path.exists(path):
            return 0
        with open(path) as f:
            return len(f.readlines())

    def test_gate(self):
        for new, old, code in (("new", "old", 0), ("same", "old", 1), ("crash", "old", 1), ("old", "new", 1)):
            with self.subTest(new=new, old=old):
                self.assertEqual(self.go("gate", new + ".bot", old + ".bot").returncode, code)

    def test_gate_without_signal(self):
        for i in range(10):
            self.w(f"pool{i}", str(1000 + i))
        r = self.go("gate", "new.bot", "old.bot")
        self.assertEqual(r.returncode, 1)
        self.assertIn("NO-SIGNAL", r.stdout)
        self.assertIn("NO-SIGNAL", self.go("deploy", "new.bot").stdout)

    def test_upload_is_off_unless_configured(self):
        del self.cfg["auto_upload"]
        self.reconf()
        self.go("gate", "new.bot", "old.bot")
        self.assertIn("person", self.go("deploy", "new.bot").stdout)
        self.assertEqual(self.uploads(), 0)

    def test_upload_is_capped(self):
        self.go("gate", "new.bot", "old.bot")
        self.assertEqual(self.go("deploy", "new.bot").returncode, 0)
        self.assertEqual(self.uploads(), 1)
        self.go("deploy", "new.bot")
        self.assertIn("cap", self.go("deploy", "new.bot").stdout)
        self.assertEqual(self.uploads(), 2)

    def test_pause(self):
        self.go("gate", "new.bot", "old.bot")
        self.go("pause")
        self.assertIn("person", self.go("deploy", "new.bot").stdout)
        self.assertEqual(self.uploads(), 0)
        self.assertIn("ALARM", self.go("status").stdout)
        self.go("resume")
        self.go("deploy", "new.bot")
        self.assertEqual(self.uploads(), 1)

    def test_needs_gate(self):
        self.assertIn("no gate report", self.go("deploy", "new.bot").stdout)
        self.assertEqual(self.uploads(), 0)

    def test_changed_file_or_engine_blocks(self):
        self.go("gate", "new.bot", "old.bot")
        self.w("engine", ENGINE + "#v2\n")
        self.assertIn("engine changed", self.go("deploy", "new.bot").stdout)
        self.w("new.bot", "81")
        self.assertIn("no gate report", self.go("deploy", "new.bot").stdout)
        self.assertEqual(self.uploads(), 0)

    def test_rule_change_voids_gate(self):
        self.go("tick")
        self.go("gate", "new.bot", "old.bot")
        self.w("rules", "v2")
        self.assertIn("[rules]", self.go("tick").stdout)
        self.assertIn("rules changed", self.go("deploy", "new.bot").stdout)
        self.assertEqual(self.uploads(), 0)
        self.assertTrue(os.path.exists(self.d + "/state/ring.flag"))
        self.go("ack")
        self.assertNotIn("ALARM", self.go("status").stdout)

    def test_check_reports_missing_parts(self):
        r = self.go("check")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ok   engine plays the current bot", r.stdout)
        self.assertIn("BAD  AI is configured", r.stdout)

    @unittest.skipUnless(SANDBOX, "needs a working bwrap")
    def test_check_tries_the_ai_inside_the_sandbox(self):
        self.w("secret", "s")
        probe = f"import os, sys; sys.exit(os.path.exists({self.d + '/secret'!r}))"
        self.reconf(auto={"agent_cmd": ["true"], "agent_check_cmd": [sys.executable, "-I", "-c", probe]})
        self.assertIn("ok   AI command", self.go("check").stdout)

    def test_replay_shows_when_it_would_ring(self):
        self.reconf(sources=[{"name": "chat", "kind": "file", "path": "x", "watch": "match", "match": ["patch"]}])
        self.w("feed", "2030-01-05 10:00 hello\n2030-01-05 11:00 patch 2 released\n")
        argv = [sys.executable, "-I", str(KOH / "replay.py"), self.d + "/c.json", self.d + "/feed"]
        r = subprocess.run(argv, capture_output=True, text=True, check=False)
        self.assertIn("05 11:00 AI JOB 2030-01-05 11:00 patch 2 released", r.stdout, r.stderr)


@unittest.skipUnless(SANDBOX, "needs a working bwrap")
class AutoTests(CliTests):
    """The unattended path. The AI is a stand-in script; the sandbox is the real one."""

    def state(self):
        with open(self.d + "/state/state.json") as f:
            return json.load(f)

    def night(self):
        return self.run_tool("auto_night.py")

    def auto(self, agent, **changes):
        fetch = f'import os; [open(f"engine_v{{i}}", "w").write({ENGINE!r} + f"#v{{i}}\\n") for i in (1, 2, 9, 10)]'
        self.w("fetch.py", fetch)
        os.makedirs(self.d + "/kit", exist_ok=True)
        self.w("kit/agent.py", agent)
        settings = {"agent_cmd": [sys.executable, "-I", "kit/agent.py"], "agent_minutes": 1, "attempts": 2,
                    "kit": "kit", "upload_wait_minutes": 0, "fetch_cmd": [sys.executable, self.d + "/fetch.py"],
                    "fetch_wait_minutes": 0, "engine_glob": "engine_v*"}
        self.reconf(auto=dict(settings, **changes))
        self.go("tick")
        self.w("rules", "v2")
        self.assertIn("QUEUE 1", self.go("tick").stdout)
        time.sleep(1.1)  # a gate in the same second as the rule change is void
        return self.night()

    def test_auto_second_attempt_uses_feedback(self):
        r = self.auto('t = open("TASK.md").read()\n'
                      'open("candidate.bot", "w").write("80" if "Last attempt" in t else "29")\n')
        self.assertEqual(self.uploads(), 1, r.stdout + r.stderr)
        st = self.state()
        self.assertEqual(st["queue"], [])
        self.assertIn("engine_v10", st["engine"])
        self.assertTrue(st["current"].endswith(".bot"))
        with open(st["current"]) as f:
            self.assertEqual(f.read(), "80")
        self.assertEqual([(x["level"], bool(x["acked"])) for x in st["alarms"]], [("rules", True), ("done", False)])
        self.assertTrue(os.path.isdir(st["docs"]))

    def test_auto_failure_calls_a_person(self):
        self.auto('open("candidate.bot", "w").write("1")')
        st = self.state()
        self.assertEqual(self.uploads(), 0)
        self.assertEqual(st["alarms"][-1]["level"], "auto")
        self.assertEqual(st["queue"], [])

    def test_new_opponents_start_a_quiet_job(self):
        self.cfg["sources"].append({"name": "opp", "kind": "files", "path": "pool*", "type": "pool",
                                    "min_new": 3, "every_minutes": 0})
        agent = ('import os\nos.makedirs("dev")\nopen("dev/n", "w").write("1")\n'
                 'os.symlink("/etc/passwd", "dev/link")\n'
                 'better = "newly published" in open("TASK.md").read() and not os.path.exists("new")\n'
                 'open("candidate.bot", "w").write("80" if better else "1")\n')
        os.makedirs(self.d + "/kit")
        self.w("kit/agent.py", agent)
        self.reconf(auto={"agent_cmd": [sys.executable, "-I", "kit/agent.py"], "agent_minutes": 1,
                          "attempts": 1, "kit": "kit"})
        self.assertNotIn("QUEUE", self.go("tick").stdout)
        self.w("poolx1", "7")
        self.w("poolx2", "8")
        self.assertNotIn("QUEUE", self.go("tick").stdout)
        self.w("poolx3", "9")
        self.assertIn("QUEUE 1", self.go("tick").stdout)
        r = self.night()
        self.assertEqual(self.uploads(), 1, r.stdout + r.stderr)
        self.assertTrue(os.path.islink(self.d + "/state/dev/link"))
        for i in range(3):  # next time it finds nothing better: silence
            self.w(f"pooly{i}", "5")
        self.go("tick")
        self.night()
        st = self.state()
        self.assertEqual(self.uploads(), 1)
        self.assertEqual([x["level"] for x in st["alarms"]], ["done"])
        self.assertEqual(st["queue"], [])

    def test_auto_refuses_a_link(self):
        self.auto('import os; os.symlink("/etc/hostname", "candidate.bot")')
        self.assertEqual(self.uploads(), 0)
        self.assertEqual(self.state()["alarms"][-1]["level"], "auto")

    def test_agent_cannot_see_secrets(self):
        os.environ["CTFD_TOKEN"] = "x"
        self.w("secret", "s")
        canary = os.path.expanduser("~/koh-canary")
        with open(canary, "w") as f:
            f.write("s")
        try:
            r = self.auto('import os, subprocess\n'
                          'for m in ("/mnt", os.path.expanduser("~"), "/tmp"):\n'
                          '    subprocess.run(["umount", "-l", m], capture_output=True)\n'
                          f'bad = [p for p in ({self.d + "/secret"!r}, "/mnt/c/Windows", os.path.expanduser("~/koh-canary"))\n'
                          '       if os.path.exists(p)] + [k for k in os.environ if "TOKEN" in k]\n'
                          'open("candidate.bot", "w").write("1" if bad else "80")\n')
        finally:
            del os.environ["CTFD_TOKEN"]
            os.remove(canary)
        self.assertEqual(self.uploads(), 1, r.stdout + r.stderr)

    def test_old_engine_keeps_the_rules_alarm(self):
        self.auto('open("candidate.bot", "w").write("80")', fetch_cmd=[sys.executable, "-c", "pass"], fetch_tries=1)
        st = self.state()
        self.assertEqual(self.uploads(), 1)
        self.assertEqual([(x["level"], bool(x["acked"])) for x in st["alarms"]], [("rules", False), ("done", False)])
        self.assertIn("old engine", st["alarms"][-1]["head"])

    def test_upload_retry(self):
        self.w("up.py", 'import os, sys\nn = len(open("tries").read()) if os.path.exists("tries") else 0\n'
                        'open("tries", "a").write("x")\nif n < 1:\n    sys.exit(1)\n'
                        'open(sys.argv[1], "a").write("up\\n")\n')
        self.auto('open("candidate.bot", "w").write("80")')
        self.assertEqual(self.uploads(), 1)


# AutoTests reuses CliTests' fixture only; do not run the CLI tests twice
for _name in [n for n in vars(CliTests) if n.startswith("test_")]:
    setattr(AutoTests, _name, None)


if __name__ == "__main__":
    unittest.main()
