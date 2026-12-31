#!/usr/bin/env python3
"""Join short per-challenge Markdown files into one write-up: overview page, links, attack chains, PDF.

    python3 -I writeup_pdf.py <folder>/writeup.json            # HTML only
    python3 -I writeup_pdf.py <folder>/writeup.json --pdf      # HTML, then PDF with Edge or Chrome

Start from a copy of rangekit/ctf/templates/writeup/. Files are read relative to writeup.json.
Extra Markdown on top of CommonMark and tables:

    ```chain                         boxes joined by arrows, one "step | detail" per line
    ![60|caption](img/shot.png)      figure at 60% of the page width, embedded in the HTML

Needs markdown-it-py (in the kit's Kali venv). Raw HTML in the Markdown is shown as text and the page
blocks scripts and requests, so payloads in a write-up stay harmless. Nothing is uploaded.
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import re
import shutil
import subprocess  # nosec B404 - starts the local browser only
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote

IMAGE_TYPES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".webp": "webp"}
UNFINISHED = re.compile(r"待補|<<FILL|\bTODO\b")
COLUMNS = {"point": "重點", "category": "類別", "points": "分數", "result": "成績", "solver": "主要解題者"}
BROWSERS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
)
STYLE = """
@page{size:A4;margin:12mm 14mm}
body{font:10pt/1.5 'Microsoft JhengHei','Noto Sans CJK TC',sans-serif;color:#111;margin:0}
h1{font-size:20pt;margin:0 0 2mm}h2{font-size:16pt;border-bottom:1px solid #888;margin-top:0}
h3{font-size:12.5pt;break-after:avoid;margin:10pt 0 5pt}p,ul,ol{margin:6pt 0}
.item{break-before:page}.top{float:right;font-size:10pt;font-weight:normal;margin-top:6pt}
.cover{display:flex;flex-direction:column;min-height:270mm}.cover h2{margin:3mm 0 2mm;border:0}
.cover table{width:100%}.full table:first-of-type{flex:1}.cover td,.cover th{padding:2px 7px;vertical-align:middle}
.chain{display:grid;gap:3mm 7mm;padding-right:7mm;break-inside:avoid;margin:2mm 0}
.step{position:relative;border:1px solid #4a6fa5;border-radius:4px;background:#f2f6fc;padding:5px 8px;
font-size:9pt;line-height:1.4}
.step:not(:last-child)::after{content:'\\2192';position:absolute;right:-6mm;top:50%;transform:translateY(-50%);
font-size:13pt;color:#4a6fa5}.turn:not(:last-child)::after{content:'\\21b5'}
figure{margin:3mm 0;text-align:center;break-inside:avoid}figure img{border:1px solid #bbb}
figcaption{font-size:8.5pt;color:#444;margin-top:1mm}
code,pre{font-family:Consolas,'DejaVu Sans Mono','Microsoft JhengHei',monospace;font-size:8pt}
pre{background:#f5f5f5;border:1px solid #ddd;padding:6px;line-height:1.4;white-space:pre-wrap;
overflow-wrap:anywhere;break-inside:avoid}p:has(+pre){break-after:avoid}
p,li,td{overflow-wrap:anywhere}table{border-collapse:collapse}td,th{border:1px solid #999;padding:3px 6px}
"""


def chain(text: str) -> str:
    """Draw one "step | detail" per line as numbered boxes joined by arrows."""
    rows = [row for row in text.strip().splitlines() if row.strip()]
    cols = 4 if len(rows) == 4 or len(rows) > 6 else 3
    boxes = []
    for number, row in enumerate(rows, 1):
        head, _, note = row.partition(" | ")
        turn = " turn" if number % cols == 0 else ""
        boxes.append(f'<div class="step{turn}"><b>{number}. {html.escape(head)}</b><br>{html.escape(note)}</div>')
    return f'<div class="chain" style="grid-template-columns:repeat({cols},1fr)">{"".join(boxes)}</div>\n'


def figure(folder: Path, source: str, alt: str) -> str:
    """Embed an image as a data URI; the alt text is "width|caption" or just a caption."""
    path = (folder / source).resolve()
    if not path.is_relative_to(folder.resolve()):
        raise ValueError(f"image outside the write-up folder: {source}")
    if path.suffix.lower() not in IMAGE_TYPES or not path.is_file():
        raise ValueError(f"image missing or of an unknown type: {source}")
    width, bar, caption = alt.partition("|")
    if not (bar and width.isdigit() and 1 <= int(width) <= 100):
        width, caption = "100", alt
    data = base64.b64encode(path.read_bytes()).decode()
    return (f'<figure><img style="width:{width}%" src="data:image/{IMAGE_TYPES[path.suffix.lower()]};base64,{data}">'
            f"<figcaption>{html.escape(caption)}</figcaption></figure>")


def render(text: str, folder: Path) -> str:
    """Markdown to HTML, with chain blocks and figures."""
    from markdown_it import MarkdownIt

    parser = MarkdownIt("commonmark", {"html": False}).enable("table")
    plain_fence = parser.renderer.rules["fence"]

    def fence(tokens, idx, options, env):
        token = tokens[idx]
        return chain(token.content) if token.info.strip() == "chain" else plain_fence(tokens, idx, options, env)

    def image(tokens, idx, _options, _env):
        # the parser percent-encodes spaces and non-ASCII names; the file on disk has neither encoded
        return figure(folder, unquote(tokens[idx].attrs["src"]), tokens[idx].content)

    parser.renderer.rules["fence"] = fence
    parser.renderer.rules["image"] = image
    return re.sub(r"<p>(<figure>.*?</figure>)</p>", r"\1", parser.render(text))


def overview(items: list[dict], start: int) -> str:
    """One table row per challenge, linked to its page; a column nobody filled in is left out."""
    cols = [key for key in COLUMNS if any(item.get(key) not in (None, "") for item in items)]
    rows = ["<tr><th>#</th><th>題目</th>" + "".join(f"<th>{COLUMNS[key]}</th>" for key in cols) + "</tr>"]
    for number, item in enumerate(items, start):
        cells = "".join(f"<td>{html.escape(str(item.get(key, '')))}</td>" for key in cols)
        rows.append(f'<tr><td>{number}</td><td><a href="#q{number}">{html.escape(item["title"])}</a></td>{cells}</tr>')
    return f"<table>{''.join(rows)}</table>"


def texts(value: object):
    """Every string anywhere in the configuration."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for inner in value.values() if isinstance(value, dict) else value:
            yield from texts(inner)


def build(config: dict, folder: Path) -> str:
    """Return the whole document as one self-contained HTML page."""
    title = html.escape(config["title"])
    cover = [f'<h1 id="top">{title}</h1>']
    if config.get("scoreboard"):
        cover.append(figure(folder, config["scoreboard"], config.get("scoreboard_caption", "")))
    pages, number = [], 1
    problems = ["writeup.json"] if any(UNFINISHED.search(text) for text in texts(config)) else []
    for section in config["sections"]:
        cover += [f"<h2>{html.escape(section['title'])}</h2>", overview(section["items"], number)]
        for item in section["items"]:
            text = (folder / item["file"]).read_text(encoding="utf-8-sig")
            if UNFINISHED.search(text):
                problems.append(item["file"])
            zoom = float(item.get("zoom", 1))
            if not 0.5 <= zoom <= 1:
                raise ValueError(f"zoom of {item['file']} must be between 0.5 and 1")
            pages.append(
                f'<section class="item" style="zoom:{zoom}"><h2 id="q{number}"><a class="top" href="#top">回總覽</a>'
                f"{number}. {html.escape(item['title'])}</h2>{render(text, folder)}</section>")
            number += 1
    if problems:
        raise ValueError("unfinished text (待補, TODO or <<FILL) in: " + ", ".join(problems))
    cover += [f"<p>{html.escape(note)}</p>" for note in config.get("notes", [])]
    full = " full" if len(config["sections"][0]["items"]) >= 12 else ""  # a short table looks odd when stretched
    return (
        '<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; "
        "style-src 'unsafe-inline'; img-src data:\">"
        f"<title>{title}</title><style>{STYLE}</style></head><body>"
        f'<div class="cover{full}">{"".join(cover)}</div>{"".join(pages)}</body></html>')


def find_browser() -> tuple[str, bool]:
    """Return (program, True when it is a Windows program started from WSL)."""
    for name in BROWSERS:
        if Path(name).is_file():
            return name, False
        mounted = Path("/mnt/c", *name.split("\\")[1:])
        if mounted.is_file():
            return str(mounted), True
    for name in ("chromium", "google-chrome", "chromium-browser"):
        if found := shutil.which(name):
            return found, False
    raise ValueError("no Edge, Chrome or Chromium found: open the HTML and print it to PDF by hand")


def print_pdf(page: Path, target: Path, max_mb: float = float("inf")) -> None:
    """Print the page with a headless browser and a throw-away profile; keep the old PDF on any failure."""
    program, from_wsl = find_browser()

    def native(path: Path) -> str:
        if not from_wsl:
            return str(path)
        return subprocess.run(  # nosec B603 B607
            ["wslpath", "-w", str(path)], check=True, capture_output=True, text=True).stdout.strip()

    fresh = target.with_name(target.name + ".new")
    fresh.unlink(missing_ok=True)
    # A Windows browser cannot keep its profile on the WSL file system.
    if from_wsl and not page.is_relative_to("/mnt"):
        raise ValueError("put the write-up folder under /mnt/c: the Windows browser prints it from there")
    with tempfile.TemporaryDirectory(dir=page.parent, prefix=".browser-", ignore_cleanup_errors=True) as profile:
        url = "file:///" + native(page).replace("\\", "/").lstrip("/").replace("%", "%25").replace("#", "%23")
        subprocess.run(  # nosec B603
            [program, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={native(Path(profile))}",
             "--no-pdf-header-footer", f"--print-to-pdf={native(fresh)}", url.replace(" ", "%20")],
            check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not fresh.is_file() or fresh.read_bytes()[:5] != b"%PDF-":
        raise ValueError("the browser wrote no PDF")
    if fresh.stat().st_size / 1_000_000 > max_mb:
        raise ValueError(f"the PDF is larger than the limit of {max_mb} MB: see {fresh.name}")
    fresh.replace(target)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("config", type=Path, help="writeup.json")
    parser.add_argument("--pdf", action="store_true", help="also print the page to PDF")
    args = parser.parse_args(argv)
    folder = args.config.resolve().parent
    try:
        config = json.loads(args.config.read_text(encoding="utf-8-sig"))
        page = folder / f"{config['output']}.html"
        page.write_text(build(config, folder), encoding="utf-8", newline="\n")
        print(f"wrote {page}")
        if args.pdf:
            target = page.with_suffix(".pdf")
            print_pdf(page, target, config.get("max_mb", float("inf")))
            size = target.stat().st_size / 1_000_000
            print(f"wrote {target} ({size:.1f} MB)")
    except (OSError, KeyError, ValueError, ImportError, subprocess.SubprocessError) as error:
        print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
