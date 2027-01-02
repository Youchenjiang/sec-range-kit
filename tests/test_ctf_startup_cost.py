"""The start-up cost helper splits the first request of a transcript and prints no message text."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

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
        path.write_text("".join(json.dumps(record) + "\n" for record in records) + "broken line\n", encoding="utf-8")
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

    def test_output_has_sizes_but_no_message_text(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, startup_cost.main([str(self.transcript(RECORDS)), "--top", "1"]))
        self.assertIn("400 tokens before the first answer", out.getvalue())
        self.assertIn("(1 more)", out.getvalue())
        self.assertNotIn(SECRET, out.getvalue())

    def test_unusable_transcripts_exit_1(self) -> None:
        for name, records in {"no shape": RECORDS[1:], "no answer": RECORDS[:-2], "empty": []}.items():
            with self.subTest(case=name), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(1, startup_cost.main([str(self.transcript(records))]))
                self.assertIn("cannot measure", err.getvalue())

    def test_newest_transcript_of_a_folder(self) -> None:
        work = Path("/work/ctf_2030")
        with self.assertRaises(FileNotFoundError):
            startup_cost.newest_transcript(work, home=self.dir)
        name = "".join(c if c.isalnum() else "-" for c in str(work))
        projects = self.dir / ".claude" / "projects" / name
        projects.mkdir(parents=True)
        for stamp, item in enumerate(("b.jsonl", "a.jsonl"), start=1):
            (projects / item).write_text("", encoding="utf-8")
            os.utime(projects / item, (stamp, stamp))
        self.assertEqual("a.jsonl", startup_cost.newest_transcript(work, home=self.dir).name)


if __name__ == "__main__":
    unittest.main()
