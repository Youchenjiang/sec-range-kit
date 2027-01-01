#!/usr/bin/env python3
"""Offline triage of suspicious .eml files.

Reads mail from disk and prints what an analyst needs first: headers and
authentication results, parts with hashes, DKIM body hash, links whose text
shows one host while the href opens another, hidden text and defanged links.

Nothing is fetched, resolved, rendered or executed. Mail is attacker data, so
control characters are replaced before printing and URLs are defanged.

    python -m rangekit.dfir.eml report <mail or folder> [--only 0,3] [--text] [--grep REGEX]
    python -m rangekit.dfir.eml links <mail or folder> --out links.txt [--match REGEX]

Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import re
import sys
from collections import Counter
from email import message_from_bytes, policy
from email.header import decode_header, make_header
from email.message import Message
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from rangekit.common.safe_paths import resolve_cli_path

COMMON_HEADERS = frozenset(
    """delivered-to received x-received arc-seal arc-message-signature arc-authentication-results
    return-path received-spf authentication-results dkim-signature from to cc subject date message-id
    mime-version content-type content-transfer-encoding x-google-smtp-source x-google-dkim-signature
    x-gm-message-state list-unsubscribe list-unsubscribe-post reply-to feedback-id sender list-id
    precedence""".split()
)
URL = re.compile(r"https?://[^\s\"'<>)]+", re.IGNORECASE)
SHOWN_HOST = re.compile(r"(?:https?://|(?=www\.))([\w.-]+)", re.IGNORECASE)
HIDDEN_STYLE = re.compile(r"display:none|visibility:hidden|font-size:0(?![.\d])|opacity:0(?![.\d])")
# a link text that is nothing but a host name, optionally with a path
BARE_HOST = re.compile(r"((?:[a-z0-9-]+\.)+[a-z]{2,})(?:[/?#]\S*)?", re.IGNORECASE)
FILE_SUFFIXES = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".htm",
                 ".html", ".txt", ".exe")
SCHEME = re.compile(r"([a-z][a-z0-9+.-]+):", re.IGNORECASE)
ZERO_WIDTH = re.compile("[\u200b-\u200f\u2060-\u2064\ufeff\U000e0000-\U000e007f]")
OPT_OUT = r"unsub|opt-?out"
VOID_TAGS = frozenset("area base br col embed hr img input link meta source track wbr".split())
UNSEEN_TAGS = frozenset(("style", "script", "title"))
# one class or id, optionally on a tag name; combinators would need a real selector engine
SIMPLE_SELECTOR = re.compile(r"[a-z0-9]*([.#])([\w-]+)", re.IGNORECASE)
MAX_MB = 50


def hides(style: str) -> bool:
    return bool(HIDDEN_STYLE.search(style.replace(" ", "").lower()))


def hidden_selectors(css: str) -> set[str]:
    """``.class`` and ``#id`` names that a stylesheet rule hides."""
    found = set()
    # split instead of regex: a hostile style sheet must not cost quadratic time
    first, *commented = css.split("/*")
    for rule in (first + "".join(part.partition("*/")[2] for part in commented)).split("}"):
        head, _, body = rule.rpartition("{")
        selectors = head.rpartition("{")[2]  # drops an enclosing @media
        if hides(body):
            matches = (SIMPLE_SELECTOR.fullmatch(item.strip()) for item in selectors.split(","))
            found.update(match.group(1) + match.group(2) for match in matches if match)
    return found


def clean(value: object, limit: int = 300) -> str:
    """One printable line: control and format characters from mail never reach the terminal."""
    line = " ".join(str(value).split())
    return "".join(c if c.isprintable() else "?" for c in line)[:limit]


def defang(text: str) -> str:
    """Rewrite every URL in ``text`` so that nothing turns it into a clickable link."""
    def rewrite(match: re.Match[str]) -> str:
        url = match.group()
        return "hxxp" + url[4:].replace(".", "[.]")

    return URL.sub(rewrite, text)


def defang_target(target: str) -> str:
    """Defang a link target of any scheme, including scheme-less and relative ones."""
    scheme = SCHEME.match(target)
    if scheme and scheme.group(1).lower() not in ("http", "https"):
        # javascript:, data: and the like stay inert when copied
        target = f"{scheme.group(1)}[:]{target[scheme.end():]}"
    return re.sub(r"^http", "hxxp", target, flags=re.IGNORECASE).replace(".", "[.]")


def host_of(url: str) -> str | None:
    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


class Page(HTMLParser):
    """Collect links, anchor text, comments and visible or hidden text without rendering."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: dict[str, None] = {}
        self.hrefs: list[str] = []
        self.anchors: list[tuple[str, str]] = []
        self.comments: list[str] = []
        self.text: list[str] = []
        self.hidden: list[str] = []
        self.scripts = 0
        self.forms = 0
        self._open: list[tuple[str, bool]] = []
        self._anchor: tuple[str, list[str]] | None = None
        self._hidden_names: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        for name in ("href", "src", "action"):
            if values.get(name):
                self.links.setdefault(values[name].strip(), None)
        self.scripts += tag == "script"
        self.forms += tag == "form"
        if tag in ("a", "area") and values.get("href"):
            self.hrefs.append(values["href"].strip())
        if tag == "a":
            self._close_anchor()
            if values.get("href"):
                self._anchor = (values["href"].strip(), [])
        if tag not in VOID_TAGS:
            names = {"." + name for name in values.get("class", "").split()} | {"#" + values.get("id", "")}
            hidden = "hidden" in values or hides(values.get("style", "")) or bool(names & self._hidden_names)
            self._open.append((tag, hidden))

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._close_anchor()
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index][0] == tag:
                del self._open[index:]
                break

    def handle_data(self, data: str) -> None:
        if self._open and self._open[-1][0] == "style":
            self._hidden_names |= hidden_selectors(data)
        if any(tag in UNSEEN_TAGS for tag, _ in self._open):
            return
        if self._anchor:
            self._anchor[1].append(data)
        if data.strip():
            (self.hidden if any(hidden for _, hidden in self._open) else self.text).append(data)

    def handle_comment(self, data: str) -> None:
        # Outlook conditional comments are layout noise.
        if data.strip() and not data.lstrip().startswith(("[if", "<![endif", "[endif")):
            self.comments.append(data)

    def close(self) -> None:
        super().close()
        self._close_anchor()

    def _close_anchor(self) -> None:
        if self._anchor:
            self.anchors.append((self._anchor[0], "".join(self._anchor[1]).strip()))
            self._anchor = None


def parse_html(text: str) -> Page:
    page = Page()
    page.feed(text)
    page.close()
    return page


def shown_host(text: str) -> str | None:
    """The host a link text claims to open, if it names one."""
    match = SHOWN_HOST.search(text)
    if match:
        return match.group(1).rstrip(".").lower()
    bare = BARE_HOST.fullmatch(text.rstrip("."))
    if bare and not bare.group(1).lower().endswith(FILE_SUFFIXES):
        return bare.group(1).lower()
    return None


def mismatched_links(page: Page) -> list[tuple[str, str]]:
    """(host shown in the link text, real href target) where the two differ."""
    found = []
    for href, text in page.anchors:
        shown = shown_host(text)
        real = host_of(href) or ""
        # a relative link names no host, so there is nothing to compare
        if not shown or not (real or SCHEME.match(href)):
            continue
        if shown.removeprefix("www.") != real.removeprefix("www."):
            found.append((shown, real or href))
    return found


def canonical_body(body: bytes, relaxed: bool) -> bytes:
    """RFC 6376 section 3.4 body canonicalization of a CRLF body."""
    lines = body.split(b"\r\n")
    if relaxed:
        lines = [re.sub(rb"[ \t]+", b" ", line).rstrip(b" ") for line in lines]
    while lines and not lines[-1]:
        lines.pop()
    if not lines:
        return b"" if relaxed else b"\r\n"
    return b"\r\n".join(lines) + b"\r\n"


def dkim_body_hashes(raw: bytes) -> list[dict[str, str]]:
    """Recompute ``bh=`` of every DKIM-Signature. This checks the body only, not the signature."""
    wire = re.sub(rb"\r?\n", b"\r\n", raw)
    body = wire.partition(b"\r\n\r\n")[2]
    results = []
    for signature in message_from_bytes(wire, policy=policy.compat32).get_all("DKIM-Signature", []):
        tags = {}
        for item in str(signature).split(";"):
            name, found, value = item.partition("=")
            if found:
                tags[name.strip()] = re.sub(r"\s+", "", value)
        mode = tags.get("c", "simple/simple").split("/")
        data = canonical_body(body, len(mode) > 1 and mode[1] == "relaxed")
        length = tags.get("l", "")
        if length.isdecimal():
            data = data[:int(length)]
        algorithm = "sha1" if tags.get("a", "").endswith("sha1") else "sha256"
        digest = base64.b64encode(hashlib.new(algorithm, data).digest()).decode()
        results.append({
            "domain": tags.get("d", ""),
            "result": "match" if digest == tags.get("bh") else "MISMATCH",
            "length": length,
        })
    return results


def decoded_header(value: object) -> str:
    try:
        return str(make_header(decode_header(str(value))))
    except (ValueError, LookupError):
        return str(value)


def part_text(part: Message, body: bytes) -> str:
    try:
        return body.decode(part.get_content_charset() or "utf-8", "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


def leaf_parts(message: Message) -> list[tuple[Message, bytes]]:
    return [(part, part.get_payload(decode=True) or b"") for part in message.walk() if not part.is_multipart()]


def header_lines(message: Message) -> list[str]:
    lines = []
    for name in ("From", "Reply-To", "Return-Path", "To", "Subject", "Date", "Message-ID"):
        lines.append(f"  {name}: {defang(clean(decoded_header(message.get(name, ''))))}")
    for value in message.get_all("Authentication-Results", []):
        results = re.findall(r"(?:spf|dkim|dmarc|arc)=\w+[^;]*", " ".join(str(value).split()))
        lines.append("  auth: " + defang(clean(" | ".join(results), 600)))
    for value in message.get_all("Received", []):
        lines.append("  received: " + defang(clean(value)))
    for name, value in message.items():
        if name.lower() not in COMMON_HEADERS:
            lines.append(f"  other header {clean(name, 60)}: {defang(clean(decoded_header(value), 220))}")
    return lines


def html_lines(page: Page, show_text: bool) -> list[str]:
    lines = [f"    scripts={page.scripts} forms={page.forms}"]
    lines += [f"    SHOWN {clean(shown).replace('.', '[.]')} -> REAL {clean(defang_target(real))}"
              for shown, real in mismatched_links(page)]
    lines += [f"    link {clean(defang_target(link))}" for link in page.links]
    lines += [f"    hidden text: {defang(clean(text))}" for text in page.hidden]
    lines += [f"    comment: {defang(clean(text, 200))}" for text in page.comments]
    if show_text:
        lines.append("    text: " + defang(clean(" ".join(page.text), 4000)))
    return lines


def part_lines(part: Message, body: bytes, show_text: bool, needle: re.Pattern[bytes] | None) -> list[str]:
    lines = [
        f"  part {clean(part.get_content_type())} name={defang(clean(decoded_header(part.get_filename() or '-')))} "
        f"{len(body)} bytes sha256={hashlib.sha256(body).hexdigest()} magic={defang(repr(body[:8]))}"
    ]
    if needle:
        lines += [f"    GREP {defang(clean(match.group().decode('utf-8', 'replace'), 150))!r}"
                  for match in needle.finditer(body)]
    if part.get_content_maintype() != "text":
        return lines
    text = part_text(part, body)
    invisible = ZERO_WIDTH.findall(text)
    if invisible:
        lines.append(f"    zero-width characters: {len(invisible)} {sorted({hex(ord(c)) for c in invisible})}")
    if part.get_content_type() == "text/html":
        return lines + html_lines(parse_html(text), show_text)
    lines += [f"    link {clean(defang_target(url))}" for url in dict.fromkeys(URL.findall(text))]
    if show_text:
        lines.append("    text: " + defang(clean(text, 4000)))
    return lines


def report(path: Path, show_text: bool = False, needle: re.Pattern[bytes] | None = None) -> str:
    raw = path.read_bytes()
    message = message_from_bytes(raw, policy=policy.compat32)
    lines = [f"{clean(path.name)}  {len(raw)} bytes  sha256={hashlib.sha256(raw).hexdigest()}"]
    lines += header_lines(message)
    for check in dkim_body_hashes(raw):
        partial = f" (only the first {check['length']} bytes are signed)" if check["length"] else ""
        lines.append(f"  dkim body hash d={clean(check['domain'])}: {check['result']}{partial}")
    hosts: Counter[str] = Counter()
    for part, body in leaf_parts(message):
        lines += part_lines(part, body, show_text, needle)
        if part.get_content_maintype() == "text":
            hosts.update(host_of(url) or "(unparseable)" for url in URL.findall(part_text(part, body)))
    top = ", ".join(f"{clean(host).replace('.', '[.]')} x{count}" for host, count in hosts.most_common(15))
    lines.append(f"  url hosts: {top or '-'}")
    return "\n".join(lines)


def first_link(path: Path, match: re.Pattern[str], skip: re.Pattern[str]) -> str | None:
    """First http(s) link of a mail that matches ``match`` and is not an opt-out link."""
    message = message_from_bytes(path.read_bytes(), policy=policy.compat32)
    parts = leaf_parts(message)
    candidates: list[str] = []
    for part, body in parts:
        if part.get_content_type() == "text/html":
            candidates += parse_html(part_text(part, body)).hrefs
    for part, body in parts:
        if part.get_content_type() == "text/plain":
            candidates += URL.findall(part_text(part, body))
    for url in candidates:
        usable = url.isascii() and re.fullmatch(r"https?://\S+", url, re.IGNORECASE)
        if usable and match.search(url) and not skip.search(url):
            return url
    return None


def mail_files(source: Path) -> list[Path]:
    if source.is_file():
        return [source]
    # plain Path order ignores case on Windows only; mail numbers must be the same on every system
    found = (p for p in source.rglob("*")
             # a link inside the folder must not pull in a file from outside it
             if p.is_file() and p.suffix.lower() == ".eml" and p.resolve().is_relative_to(source))
    return sorted(found, key=lambda p: p.relative_to(source).as_posix())


def too_large(path: Path, max_mb: int) -> bool:
    """A mail is held in memory several times over while parsed, so huge ones are left out, loudly."""
    size = path.stat().st_size
    if size <= max_mb * 1024 * 1024:
        return False
    print(f"SKIPPED {clean(path.name)}: {size} bytes is over --max-mb {max_mb}", file=sys.stderr)
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rangekit.dfir.eml", description="Offline .eml triage.")
    commands = parser.add_subparsers(dest="command", required=True)
    triage = commands.add_parser("report", help="print the triage report of each mail")
    triage.add_argument("source", help="one .eml file or a folder of them")
    triage.add_argument("--only", help="comma-separated mail numbers, as printed by a full report")
    triage.add_argument("--text", action="store_true", help="also print the visible text")
    triage.add_argument("--grep", help="regex to search in every decoded part")
    triage.add_argument("--max-mb", type=int, default=MAX_MB, help="skip larger mails (default: %(default)s)")
    links = commands.add_parser("links", help="write one defanged link per mail, for the link lab")
    links.add_argument("source", help="one .eml file or a folder of them")
    links.add_argument("--out", required=True, help="output file; it holds recipient ids, keep it private")
    links.add_argument("--match", default="", help="only links matching this regex")
    links.add_argument("--skip", default=OPT_OUT, help="never take links matching this regex (default: opt-out)")
    links.add_argument("--max-mb", type=int, default=MAX_MB, help="skip larger mails (default: %(default)s)")
    return parser


def run(args: argparse.Namespace) -> int:
    source = resolve_cli_path(args.source)
    mails = mail_files(source)
    if not mails:
        print(f"no .eml file in {source}", file=sys.stderr)
        return 1
    if args.command == "report":
        wanted = {int(item) for item in args.only.split(",")} if args.only else None
        needle = re.compile(args.grep.encode()) if args.grep else None
        for number, path in enumerate(mails):
            if (wanted is None or number in wanted) and not too_large(path, args.max_mb):
                print("=" * 100)
                print(f"[{number:02}] {report(path, args.text, needle)}")
        return 0
    return write_links(mails, args)


def write_links(mails: list[Path], args: argparse.Namespace) -> int:
    out = resolve_cli_path(args.out)
    if out.suffix.lower() == ".eml" or out in mails:
        raise ValueError(f"--out must not be a mail: {out}")
    match, skip = re.compile(args.match, re.IGNORECASE), re.compile(args.skip or r"(?!)", re.IGNORECASE)
    found = [(number, first_link(path, match, skip)) for number, path in enumerate(mails)
             if not too_large(path, args.max_mb)]
    lines = [f"{number:02} {'hxxp' + url[4:].replace('.', '[.]')}" for number, url in found if url]
    out.write_text("".join(line + "\n" for line in lines), encoding="ascii")
    print(f"{len(lines)} of {len(mails)} mails have a link")
    return 0


def main(argv: list[str] | None = None) -> int:
    # A console code page that cannot show a character must not end the run.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        return run(build_parser().parse_args(argv))
    except (OSError, ValueError, re.error) as error:  # UnsafePathError is a ValueError
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
