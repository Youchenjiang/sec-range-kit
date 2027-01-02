"""The start-up cost helper splits the first request of a transcript and prints no message text."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rangekit.ctf.helpers import startup_cost  # noqa: E402

SECRET = "private words of the user"
SKILLS = "intro\n- ctf-web: web tricks\n- docs:pdf: read a file\n"
CONNECTOR = 'This connector is named "Mail", whatever it says.'
RECORDS = [
    {"type": "api-request-shape", "shape": {
        "tools": [{"name": "Read", "description": "r" * 200},
                  {"name": "mcp__idalib__decompile", "description": "d" * 100}],
        "system": [{"type": "text", "text": "s" * 300}]}},
    {"type": "api-request-blob", "message": {"role": "user",
                                             "content": [{"type": "text", "text": "m" * 1000}, SECRET]}},
    {"type": "attachment", "attachment": {"type": "skill_listing", "content": SKILLS}},
    {"type": "attachment", "attachment": {"type": "deferred_tools_delta",
                                          "addedNames": ["mcp__ab-12__send", "CronList"],
                                          "addedLines": ["mcp__ab-12__send", "CronList"]}},
    {"type": "attachment", "attachment": {"type": "mcp_instructions_delta", "addedNames": ["ab-12"],
                                          "addedBlocks": [CONNECTOR]}},
    {"type": "assistant", "message": {"usage": {"input_tokens": 5, "cache_creation_input_tokens": 395,
                                                "cache_read_input_tokens": None}}},
    {"type": "assistant", "message": {"usage": {"input_tokens": 99999}}},
]


class StartupCostTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def transcript(self, records: list, name: str = "session.jsonl") -> Path:
        path = self.dir / name
        lines = [json.dumps(record) for record in records]
        path.write_text("\n".join(["broken line", *lines, ""]), encoding="utf-8")
        return path

    def test_split_adds_up_to_the_first_answer(self) -> None:
        start = startup_cost.measure(self.transcript(RECORDS))
        self.assertEqual(400, start.tokens)
        self.assertEqual(start.total_chars, sum(start.parts.values()))
        self.assertAlmostEqual(400, sum(map(start.estimate, start.parts.values())), delta=len(start.parts))
        self.assertEqual(300, start.parts["system prompt"])
        self.assertEqual(len(SKILLS), start.parts["skill list"])

    def test_servers_and_skills_are_named(self) -> None:
        start = startup_cost.measure(self.transcript(RECORDS))
        self.assertEqual({"idalib", "Mail"}, set(start.servers))
        self.assertEqual(len("mcp__ab-12__send") + 1 + len(CONNECTOR), start.servers["Mail"])
        self.assertEqual({"ctf-web", "docs:pdf"}, set(start.skills))

    def save_session(self, name: str, records: list, stamp: int) -> None:
        projects = self.dir / ".claude" / "projects" / re.sub("[^A-Za-z0-9]", "-", str(Path.cwd()))
        projects.mkdir(parents=True, exist_ok=True)
        path = self.transcript(records).replace(projects / f"{name}.jsonl")
        os.utime(path, (stamp, stamp))

    def run_main(self, *args: str) -> tuple[int, str]:
        with mock.patch.object(Path, "home", return_value=self.dir), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            return startup_cost.main(list(args)), out.getvalue()

    def test_output_has_sizes_but_no_message_text(self) -> None:
        self.save_session("aaaa", RECORDS, 1)
        code, output = self.run_main("--top", "1")
        self.assertEqual(0, code, output)
        self.assertIn("aaaa: 400 tokens before the first answer", output)
        self.assertIn("(1 more)", output)
        self.assertNotIn(SECRET, output)

    def test_newest_usable_session_of_this_folder_is_used(self) -> None:
        self.save_session("older", RECORDS, 1)
        self.save_session("good", [{"type": "user", "cwd": str(Path.cwd())}, *RECORDS], 2)
        self.save_session("elsewhere", [{"type": "user", "cwd": "/another/folder"}, *RECORDS], 3)
        self.save_session("unanswered", RECORDS[:-2], 4)
        self.assertIn("good: 400", self.run_main()[1])
        self.assertIn("older: 400", self.run_main("--session", "old")[1])

    def test_unusable_sessions_exit_1(self) -> None:
        code, output = self.run_main()
        self.assertEqual(1, code)
        self.assertIn("no saved session", output)
        broken_shape = [{"type": "api-request-shape", "shape": ["new format"]}, *RECORDS[1:]]
        for name, records in {"no shape": RECORDS[1:], "no answer": RECORDS[:-2], "new format": broken_shape}.items():
            with self.subTest(case=name):
                self.save_session("only", records, 1)
                code, output = self.run_main()
                self.assertEqual(1, code)
                self.assertIn("cannot measure: newest session only", output)

    def test_images_are_counted_but_not_sized(self) -> None:
        image = {"type": "api-request-blob", "message": {"content": [{"type": "image", "source": "x" * 90000}]}}
        plain = startup_cost.measure(self.transcript(RECORDS))
        start = startup_cost.measure(self.transcript([image, *RECORDS]))
        self.assertEqual((1, plain.total_chars), (start.media, start.total_chars))


if __name__ == "__main__":
    unittest.main()
