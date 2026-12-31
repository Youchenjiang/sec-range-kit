"""The write-up builder draws chains, embeds images and refuses unfinished or unsafe input."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rangekit.ctf.helpers import writeup_pdf  # noqa: E402

TEMPLATE = ROOT / "rangekit" / "ctf" / "templates" / "writeup"
HAS_MARKDOWN = importlib.util.find_spec("markdown_it") is not None


def make_folder(case: unittest.TestCase) -> Path:
    """An empty write-up folder that is removed with its parent after the test."""
    temp = tempfile.TemporaryDirectory()
    case.addCleanup(temp.cleanup)
    folder = Path(temp.name) / "doc"
    folder.mkdir()
    return folder


class PartsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = make_folder(self)

    def test_chain_numbers_and_escapes_the_steps(self) -> None:
        drawn = writeup_pdf.chain("one | <script>\ntwo | b\nthree | c\nfour | d\n")
        self.assertEqual(4, drawn.count('class="step'))
        self.assertIn("repeat(4,1fr)", drawn)
        self.assertIn("&lt;script&gt;", drawn)
        self.assertNotIn("<script>", drawn)

    def test_figure_is_embedded_with_width_and_caption(self) -> None:
        (self.folder / "a.png").write_bytes(b"x")
        drawn = writeup_pdf.figure(self.folder, "a.png", "60|board")
        self.assertIn("width:60%", drawn)
        self.assertIn("data:image/png;base64,eA==", drawn)
        self.assertIn("<figcaption>board</figcaption>", drawn)

    def test_figure_refuses_outside_and_missing_files(self) -> None:
        (self.folder.parent / "b.png").write_bytes(b"x")
        for source in ("../b.png", "none.png"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                writeup_pdf.figure(self.folder, source, "")

    def test_oversized_pdf_keeps_the_old_one(self) -> None:
        target = self.folder / "w.pdf"
        target.write_bytes(b"old")

        def browser(command, **_kwargs):
            (self.folder / "w.pdf.new").write_bytes(b"%PDF-" + b"x" * 2_000_000)

        with mock.patch.object(writeup_pdf, "find_browser", return_value=("browser", False)), \
                mock.patch.object(writeup_pdf.subprocess, "run", browser), \
                self.assertRaisesRegex(ValueError, "larger than the limit"):
            writeup_pdf.print_pdf(self.folder / "w.html", target, 1)
        self.assertEqual(b"old", target.read_bytes())

    def test_overview_leaves_out_empty_columns(self) -> None:
        table = writeup_pdf.overview([{"title": "a<b", "points": 0}], 3)
        self.assertIn('<a href="#q3">a&lt;b</a>', table)
        self.assertIn("分數", table)
        self.assertNotIn("成績", table)


@unittest.skipUnless(HAS_MARKDOWN, "needs markdown-it-py")
class BuildTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = make_folder(self)

    def page(self, text: str) -> str:
        (self.folder / "x.md").write_text(text, encoding="utf-8")
        config = {"title": "T", "sections": [{"title": "S", "items": [{"title": "X", "file": "x.md"}]}]}
        return writeup_pdf.build(config, self.folder)

    def test_template_builds(self) -> None:
        config = json.loads((TEMPLATE / "writeup.json").read_text(encoding="utf-8"))
        page = writeup_pdf.build(config, TEMPLATE)
        self.assertEqual(1, page.count('class="chain"'))
        self.assertIn('href="#q1"', page)
        self.assertIn('id="q1"', page)

    def test_image_names_with_spaces_or_chinese_are_found(self) -> None:
        for name in ("my board.png", "截圖.png"):
            with self.subTest(name=name):
                (self.folder / name).write_bytes(b"x")
                self.assertIn("data:image/png;base64,eA==", self.page(f"![board](<{name}>)\n"))

    def test_payloads_stay_text(self) -> None:
        page = self.page("<script>alert(1)</script>\n\n```html\n<img src=x onerror=alert(1)>\n```\n")
        self.assertNotIn("<script", page)
        self.assertNotIn("<img", page)

    def test_unfinished_overview_text_is_refused(self) -> None:
        (self.folder / "x.md").write_text("done", encoding="utf-8")
        item = {"title": "X", "file": "x.md", "point": "TODO"}
        config = {"title": "T", "sections": [{"title": "S", "items": [item]}]}
        with self.assertRaisesRegex(ValueError, "writeup.json"):
            writeup_pdf.build(config, self.folder)

    def test_unfinished_text_is_refused(self) -> None:
        for text in ("待補", "TODO: flag", "<<FILL: name>>"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "x.md"):
                self.page(text)


if __name__ == "__main__":
    unittest.main()
