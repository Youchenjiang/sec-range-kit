"""Offline .eml triage on synthetic mail."""
import base64
import contextlib
import hashlib
import io
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path

from rangekit.dfir import eml

# Built from pieces so that no literal cleartext URL sits in the source.
HTTP = "http:" + "//"
HTML = f"""<html><head><title>t</title><style>a{{}}</style></head><body>
<!-- build 7 --><!--[if mso]>x<![endif]-->
<a href="{HTTP}evil.test/click?id=42">www.bank.test</a>
<a href="https://www.bank.test/help">https://bank.test</a>
<a href="https://news.test/unsubscribe">Unsubscribe</a>
<div style="display: none"><p>secret filler</p></div>
<p>Pay now\u200b</p><img src="https://track.test/p.gif"><form action="/post"></form>
<script>var a = "not text";</script>
</body></html>"""
BODY = b"Hello   world \r\nsecond line\t\r\n\r\n\r\n"


def signed_mail(canonical: bytes, mode: str) -> bytes:
    digest = base64.b64encode(hashlib.sha256(canonical).digest()).decode()
    head = f"DKIM-Signature: v=1; a=rsa-sha256; c={mode}; d=example.test; s=x;\r\n bh={digest}; b=AAAA\r\n"
    return head.encode() + b"Subject: s\r\n\r\n" + BODY


def sample() -> bytes:
    message = EmailMessage()
    message["From"] = "Bank <alert@sender.test>"
    message["Subject"] = "Urgent \x1b[31mred"
    message["X-Campaign"] = f"{HTTP}evil.test/c"
    message.set_content("See https://plain.test/a\n")
    message.add_alternative(HTML, subtype="html")
    return bytes(message)


class EmlTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.mail = self.folder / "a.eml"
        self.mail.write_bytes(sample())

    def test_report_lists_the_findings_defanged(self) -> None:
        text = eml.report(self.mail, show_text=True)
        self.assertIn("SHOWN www[.]bank[.]test -> REAL evil[.]test", text)
        self.assertEqual(1, text.count("SHOWN "), "the same host with or without www is not a mismatch")
        self.assertIn("hidden text: secret filler", text)
        self.assertIn("comment: build 7", text)
        self.assertNotIn("comment: [if", text)
        self.assertIn("zero-width characters: 1 ['0x200b']", text)
        self.assertIn("scripts=1 forms=1", text)
        self.assertNotIn("not text", text)
        self.assertNotIn(HTTP, text)
        self.assertNotIn("https://", text)
        self.assertNotIn("\x1b", text)

    def test_dkim_body_hash_both_canonicalizations(self) -> None:
        cases = {
            "relaxed/relaxed": b"Hello world\r\nsecond line\r\n",
            "relaxed/simple": b"Hello   world \r\nsecond line\t\r\n",
        }
        for mode, canonical in cases.items():
            with self.subTest(mode=mode):
                raw = signed_mail(canonical, mode)
                self.assertEqual("match", eml.dkim_body_hashes(raw)[0]["result"])
                self.assertEqual("MISMATCH", eml.dkim_body_hashes(raw + b"added\r\n")[0]["result"])
                self.assertEqual("match", eml.dkim_body_hashes(raw.replace(b"\r\n", b"\n"))[0]["result"])

    def test_mail_without_a_body(self) -> None:
        raw = b"DKIM-Signature: v=1; a=rsa-sha256; bh=x; d=example.test\r\nSubject: s\r\n"
        self.assertEqual("MISMATCH", eml.dkim_body_hashes(raw)[0]["result"])
        self.mail.write_bytes(raw)
        self.assertIn("url hosts: -", eml.report(self.mail))

    def test_unknown_charset_and_grep(self) -> None:
        self.mail.write_bytes(b"Content-Type: text/plain; charset=no-such\r\n\r\nmarker{1}\r\n")
        self.assertIn("GREP 'marker{1}'", eml.report(self.mail, needle=eml.re.compile(rb"marker\{\d\}")))

    @staticmethod
    def run_main(*argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = eml.main(list(argv))
        return code, out.getvalue()

    def test_links_are_defanged_and_skip_opt_out(self) -> None:
        (self.folder / "b.eml").write_bytes(b"Subject: none\r\n\r\nno link\r\n")
        target = self.folder / "links.txt"
        code, output = self.run_main("links", str(self.folder), "--out", str(target))
        self.assertEqual(0, code, output)
        self.assertEqual("00 hxxp://evil[.]test/click?id=42\n", target.read_text(encoding="ascii"))
        self.run_main("links", str(self.folder), "--out", str(target), "--match", "unsubscribe", "--skip", "")
        self.assertEqual("00 hxxps://news[.]test/unsubscribe\n", target.read_text(encoding="ascii"))

    def test_mail_numbers_do_not_depend_on_the_system(self) -> None:
        (self.folder / "B.eml").write_bytes(b"x")
        self.assertEqual(["B.eml", "a.eml"], [p.name for p in eml.mail_files(self.folder)])

    def test_other_schemes_grep_hits_and_file_names_stay_inert(self) -> None:
        self.assertEqual("javascript[:]alert(1)", eml.defang_target("javascript:alert(1)"))
        self.mail.write_bytes(f'Content-Type: text/plain; name="{HTTP}evil.test"\r\n\r\n{HTTP}evil.test/x\r\n'.encode())
        text = eml.report(self.mail, needle=eml.re.compile(rb"\S*evil\S*"))
        self.assertIn("GREP", text)
        self.assertNotIn(HTTP, text)

    def test_shown_hosts_bare_names_and_relative_links(self) -> None:
        page = eml.parse_html(f'<a href="{HTTP}evil.test/">bank.test</a><a href="/login">bank.test</a>'
                              f'<a href="{HTTP}evil.test/f">report.pdf</a><a href="{HTTP}bank.test/">Bank.test/pay</a>')
        self.assertEqual([("bank.test", "evil.test")], eml.mismatched_links(page))

    def test_links_never_overwrite_a_mail(self) -> None:
        before = self.mail.read_bytes()
        for out in (self.mail, self.folder / "new.eml"):
            self.assertEqual(2, self.run_main("links", str(self.folder), "--out", str(out))[0])
        self.assertEqual(before, self.mail.read_bytes())
        self.assertFalse((self.folder / "new.eml").exists())

    def test_relaxed_empty_body_is_empty(self) -> None:
        # RFC 6376 3.4.4: unlike "simple", "relaxed" turns an empty body into no bytes at all
        self.assertEqual(b"", eml.canonical_body(b" \r\n\r\n", relaxed=True))
        self.assertEqual(b"\r\n", eml.canonical_body(b"", relaxed=False))

    def test_text_hidden_by_a_stylesheet(self) -> None:
        css = "/* x { */ .gone, p#no { display : none } .a .b {display:none} .seen {color:red}"
        page = eml.parse_html(f'<style>{css}</style><div class="x gone">one</div><p id="no">two</p>'
                              '<div class="b">three</div><span class="seen">four</span>')
        self.assertEqual(["one", "two"], page.hidden)
        self.assertEqual(["three", "four"], page.text)
        self.assertEqual({".a", "#b"}, eml.hidden_selectors("@media x{.a{display:none}}#b{opacity:0}/* .c{"))

    def test_oversized_mails_are_skipped_out_loud(self) -> None:
        for command in (["report"], ["links", "--out", str(self.folder / "links.txt")]):
            code, output = self.run_main(*command, str(self.mail), "--max-mb", "0")
            self.assertEqual(0, code, output)
            self.assertIn("SKIPPED a.eml", output)
            self.assertNotIn("sha256", output)

    def test_report_selects_mails_and_reports_errors(self) -> None:
        (self.folder / "b.eml").write_bytes(b"Subject: second\r\n\r\nx\r\n")
        code, output = self.run_main("report", str(self.folder), "--only", "1")
        self.assertEqual(0, code)
        self.assertIn("[01] b.eml", output)
        self.assertNotIn("[00]", output)
        self.assertEqual(2, self.run_main("report", str(self.folder), "--grep", "(")[0])


if __name__ == "__main__":
    unittest.main()
