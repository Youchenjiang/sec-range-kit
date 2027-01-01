#!/usr/bin/env python3
"""Host side: open one link in the link-lab VM, collect the evidence and list what was requested.

    python -m rangekit.vm.linklab.open_mail --vmx <file.vmx> --id 03 --proxy-host <host-only IP> \\
        --out <evidence folder> --proxy-log <proxy.log> --creds-file <outside the repository>

It ends every firefox.exe in the guest, runs open_link.ps1 there, takes two screenshots and
copies the HTTP log and HAR files back. Nothing else leaves the guest; downloads are only listed.
Guest credentials come from --creds-file (VM_GU=, VM_GP=) or the environment. vmrun takes the
password on its command line, so use a throw-away lab password only.

Standard library only.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from rangekit.common.safe_paths import resolve_cli_path
from rangekit.dfir.eml import clean, defang_target
from rangekit.vm.linklab.console import Console, default_vmcli
from rangekit.vm.vmrun_guest import GUEST_PS, REPO_ROOT, Guest, VMError, default_vmrun, load_creds_file

TASKKILL = r"C:\Windows\System32\taskkill.exe"
# background traffic of the browser and of Windows; it stays complete in proxy.log itself
BACKGROUND = r"mozilla\.(org|com)|msft|microsoft|windowsupdate|openh264|gvt1|update\.googleapis"


def open_arguments(args: argparse.Namespace, run_dir: str) -> list[str]:
    """PowerShell's arguments in the guest, one per item: vmrun quotes each of them itself."""
    for value in (args.guest_script, args.guest_links, args.proxy_host, run_dir):
        if '"' in value or value.endswith("\\"):
            raise ValueError(f"unusable in a quoted argument: {value}")
    return ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", args.guest_script, "-Id", args.id,
            "-Links", args.guest_links, "-ProxyHost", args.proxy_host, "-ProxyPort", str(args.proxy_port),
            "-OutDir", run_dir]


def requests_in(har: Path) -> list[str]:
    """One defanged line per request; a HAR is attacker-influenced data."""
    entries = json.loads(har.read_text("utf-8-sig"))["log"]["entries"]
    lines = []
    for entry in entries:
        request, response = entry["request"], entry["response"]
        content = response.get("content", {})
        lines.append(
            f"{clean(request['method'], 10)} {clean(response['status'], 5)} "
            f"{clean(defang_target(request['url']), 220)} -> {clean(defang_target(response.get('redirectURL', '')))} "
            f"[{clean(content.get('size', ''), 12)} {clean(content.get('mimeType', ''), 60)}]"
        )
    return lines


def proxy_lines(log: Path, since: datetime.datetime, hide: str) -> tuple[list[str], int]:
    """(log lines written since ``since``, number hidden as background traffic)."""
    shown, hidden = [], 0
    pattern = re.compile(hide or r"(?!)", re.IGNORECASE)
    for line in log.read_text("utf-8", errors="replace").splitlines():
        try:
            when = datetime.datetime.fromisoformat(line.split("\t", 1)[0])
        except ValueError:
            continue
        if when < since:
            continue
        if pattern.search(line):
            hidden += 1
        else:
            shown.append(clean(defang_target(line)))
    return shown, hidden


def collect(guest: Guest, guest_dir: str, downloads: str, out: Path, link_id: str) -> None:
    """Copy the HTTP log and the HAR files to the host and print what was requested."""
    # each step on its own: one missing file must not lose the rest of the evidence
    try:
        guest.get(f"{guest_dir}\\http.moz_log", str(out / "http.moz_log"))
    except VMError as error:
        print(f"no HTTP log: {error}")
    try:
        print("downloads:", clean(guest.ls(downloads)))
    except VMError as error:
        print(f"downloads not listed: {error}")
    names = [line.strip() for line in guest.ls(f"{guest_dir}\\har").splitlines()]
    names = [name for name in names if name.lower().endswith(".har")]
    print(f"har files: {len(names)}")
    for number, name in enumerate(names, 1):
        # the guest's file name is not used on the host
        target = out / f"m{link_id}_{number}.har"
        guest.get(f"{guest_dir}\\har\\{name}", str(target))
        print(f"-- {target.name}")
        try:
            print("\n".join(requests_in(target)))
        except (ValueError, KeyError, TypeError) as error:
            print(f"unreadable HAR: {clean(error)}")


def launch(guest: Guest, arguments: list[str], run_dir: str) -> None:
    """Run open_link.ps1; on a failure, end what this run left in the guest."""
    try:
        guest.run(GUEST_PS, arguments)
    except VMError:
        # a vmrun timeout ends only vmrun, so the guest script could still open the link later
        try:
            killed, failed = guest.kill_matching(run_dir)
            print(f"launch failed; ended guest processes {killed}, could not end {failed}")
        except VMError as error:
            print(f"launch failed and the guest could not be cleaned up, check the VM: {error}")
        raise


def open_mail(args: argparse.Namespace, guest: Guest, console: Console) -> Path:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    out = resolve_cli_path(args.out) / f"ev{args.id}-{stamp}"
    # a folder of its own per run, so the guest never mixes two runs
    run_dir = f"{args.guest_dir}\\{stamp}"
    arguments = open_arguments(args, run_dir)
    out.mkdir(parents=True)
    guest.run(TASKKILL, ["/F", "/IM", "firefox.exe"], check=False)
    started = datetime.datetime.now().astimezone().replace(microsecond=0)
    print(f"start {started.isoformat()}  evidence: {out}")
    launch(guest, arguments, run_dir)
    first = min(18, args.wait)
    for suffix, pause in (("a", first), ("b", args.wait - first)):
        time.sleep(pause)
        # vmcli writes to a short temporary path first, whatever --out looks like
        with tempfile.TemporaryDirectory() as folder:
            shot = Path(folder) / "shot.png"
            console.screenshot(shot)
            (out / f"m{args.id}{suffix}.png").write_bytes(shot.read_bytes())
    collect(guest, f"{run_dir}\\ev{args.id}", args.guest_downloads or f"C:\\Users\\{args.user}\\Downloads",
            out, args.id)
    if args.proxy_log:
        shown, hidden = proxy_lines(resolve_cli_path(args.proxy_log), started, args.hide)
        print(f"-- proxy ({hidden} background lines hidden)")
        print("\n".join(shown))
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rangekit.vm.linklab.open_mail", description="Open one link in the lab VM.")
    parser.add_argument("--vmx", default=os.environ.get("VM_VMX"), help="or VM_VMX")
    parser.add_argument("--id", required=True, help="link number of the list in the guest, or dry")
    parser.add_argument("--proxy-host", required=True)
    parser.add_argument("--proxy-port", type=int, default=8888)
    parser.add_argument("--out", required=True, help="evidence folder on the host, outside the repository")
    parser.add_argument("--proxy-log", help="allow_proxy log to show the lines of this run from")
    parser.add_argument("--hide", default=BACKGROUND, help="regex of proxy lines not to print")
    parser.add_argument("--creds-file", default=os.environ.get("VM_CREDS_FILE"))
    parser.add_argument("--guest-dir", default=r"C:\linklab", help="run folders are made in here")
    parser.add_argument("--guest-script", default=r"C:\linklab\open_link.ps1")
    parser.add_argument("--guest-links", default=r"C:\linklab\links.txt")
    parser.add_argument("--guest-downloads", help="default: the Downloads folder of the guest user")
    parser.add_argument("--wait", type=int, default=34, help="seconds the page gets before the second screenshot")
    parser.add_argument("--timeout", type=int, default=60, help="seconds for each guest operation")
    parser.add_argument("--vmrun", default=default_vmrun())
    parser.add_argument("--vmcli", default=default_vmcli())
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.vmx:
        parser.error("--vmx is required (or set VM_VMX)")
    if not re.fullmatch(r"\d\d+|dry", args.id):
        parser.error("--id is a link number such as 03, or dry")
    try:
        creds = load_creds_file(args.creds_file, REPO_ROOT) if args.creds_file else {}
        args.user = creds.get("VM_GU", os.environ.get("VM_GU"))
        password = creds.get("VM_GP", os.environ.get("VM_GP"))
        if not args.user:
            raise VMError("guest user missing: give --creds-file or VM_GU and VM_GP")
        guest = Guest(args.vmx, args.user, password, args.vmrun, args.timeout)
        open_mail(args, guest, Console(args.vmx, args.vmcli))
    except (OSError, ValueError, VMError, subprocess.TimeoutExpired) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
