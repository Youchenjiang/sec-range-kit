#!/usr/bin/env python3
"""Keystrokes and screenshots for a VMware guest through ``vmcli`` (no admin rights, no guest tools needed).

    python -m rangekit.vm.linklab.console --vmx <file.vmx> type "text to type"
    python -m rangekit.vm.linklab.console --vmx <file.vmx> shot <out.png>

The guest keyboard layout must be US. Standard library only.
"""
from __future__ import annotations

import argparse
import os
import shutil
import string
import subprocess
import sys
from pathlib import Path

from rangekit.common.safe_paths import resolve_cli_path

STANDARD_VMCLI = r"C:\Program Files (x86)\VMware\VMware Workstation\vmcli.exe"
TIMEOUT = 30
SHIFT = 2


def _keymap() -> dict[str, tuple[int, int]]:
    """Character to (USB HID usage id, modifier) on a US keyboard."""
    keys = {letter: (4 + i, 0) for i, letter in enumerate(string.ascii_lowercase)}
    keys.update({letter: (4 + i, SHIFT) for i, letter in enumerate(string.ascii_uppercase)})
    keys.update({digit: (30 + i, 0) for i, digit in enumerate("1234567890")})
    keys.update({symbol: (30 + i, SHIFT) for i, symbol in enumerate("!@#$%^&*()")})
    for usage, plain, shifted in ((45, "-", "_"), (46, "=", "+"), (47, "[", "{"), (48, "]", "}"), (49, "\\", "|"),
                                  (51, ";", ":"), (52, "'", '"'), (53, "`", "~"), (54, ",", "<"), (55, ".", ">"),
                                  (56, "/", "?")):
        keys[plain] = (usage, 0)
        keys[shifted] = (usage, SHIFT)
    keys.update({"\n": (40, 0), "\t": (43, 0), " ": (44, 0)})
    return keys


KEYS = _keymap()


def default_vmcli() -> str:
    """VM_VMCLI, else vmcli on PATH, else the standard VMware Workstation install path."""
    return os.environ.get("VM_VMCLI") or shutil.which("vmcli") or STANDARD_VMCLI


class Console:
    def __init__(self, vmx: str, vmcli: str | None = None) -> None:
        self.vmx = vmx
        self.vmcli = vmcli or default_vmcli()

    def _mks(self, *args: str) -> None:
        # argv list without a shell; the vmcli path is the operator's own setting
        result = subprocess.run([self.vmcli, self.vmx, "MKS", *args], capture_output=True, text=True,  # nosemgrep
                                errors="replace", timeout=TIMEOUT, check=False)
        if result.returncode:
            raise OSError(f"vmcli {args[0]} failed ({result.returncode}): {result.stderr.strip()}")

    def send_text(self, text: str) -> None:
        unknown = sorted({char for char in text if char not in KEYS})
        if unknown:
            raise ValueError(f"no US-keyboard key for {unknown}")
        for char in text:
            usage, modifier = KEYS[char]
            self._mks("sendKeyEvent", f"0x{(usage << 16) | 7:X}", str(modifier))

    def screenshot(self, target: Path) -> None:
        self._mks("captureScreenshot", str(target))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rangekit.vm.linklab.console", description="Type into a guest, or shoot it.")
    parser.add_argument("--vmx", default=os.environ.get("VM_VMX"), help="or VM_VMX")
    parser.add_argument("--vmcli", default=default_vmcli())
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("type", help="type text into the guest").add_argument("text")
    commands.add_parser("shot", help="save a screenshot").add_argument("out")
    args = parser.parse_args(argv)
    if not args.vmx:
        parser.error("--vmx is required (or set VM_VMX)")
    try:
        console = Console(args.vmx, args.vmcli)
        if args.command == "type":
            console.send_text(args.text)
        else:
            console.screenshot(resolve_cli_path(args.out))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
