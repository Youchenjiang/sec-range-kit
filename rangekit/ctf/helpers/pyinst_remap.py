#!/usr/bin/env python3
"""Unpack a PyInstaller binary and undo a shuffled opcode table, without running the target.

Use it when every decompiler prints nonsense for a bundled .pyc, including the bundled standard
library: then the interpreter's opcode numbers were shuffled. The bundled standard library is
compared with the same modules compiled by a stock Python, and that gives the table.

    python3 -I pyinst_remap.py extract <binary> <outdir>
    python3 -I pyinst_remap.py dump <outdir>/PYZ.pyz_extracted std.dat      # needs: pip install xdis
    python3 -I pyinst_remap.py dump <outdir>/<main>.pyc main.dat
    python3.X -I pyinst_remap.py remap std.dat main.dat <new-outdir>

Step 4 must run on a stock Python of the target's minor version (`uv python install 3.X`); `extract`
prints which one. It writes a .dis and a standard .pyc per module, ready for pycdc or `dis`.

Limits: PyInstaller 2.1 or later, target Python 3.7 or later, no encrypted PYZ. Tested on 3.11 only.
Do not load a shuffled .pyc with `marshal.loads` in a stock Python: it can crash the interpreter.

The target's code is never executed. Its data still goes through `marshal`, which is not safe against
crafted input: a hostile file can crash or exhaust this tool, so treat challenge files as untrusted and
run it in a throwaway VM.
"""
from __future__ import annotations

import argparse
import collections
import dis
import importlib.util
import marshal
import struct
import sys
import sysconfig
import types
import zlib
from pathlib import Path

COOKIE_MAGIC = b"MEI\x0c\x0b\x0a\x0b\x0e"
COOKIE_SIZE = 88
PYC_HEADER = 16  # Python 3.7 and later
CODE = "__code__"
FROZENSET = "__frozenset__"
SLICE = "__slice__"  # Python 3.14 stores constant slices
# attribute -> code.replace() keyword; names a Python version lacks are skipped
CODE_FIELDS = (
    "co_argcount", "co_posonlyargcount", "co_kwonlyargcount", "co_nlocals", "co_stacksize", "co_flags",
    "co_names", "co_varnames", "co_freevars", "co_cellvars", "co_filename", "co_name", "co_qualname",
    "co_firstlineno", "co_linetable", "co_exceptiontable", "co_lnotab",
)


# what a damaged or hostile input can raise
BAD_INPUT = (OSError, ValueError, ImportError, EOFError, TypeError, struct.error, zlib.error)


def load_plain(blob: bytes):
    """The only marshal reader here; see the warning about crafted input at the top."""
    return marshal.loads(blob)  # NOSONAR  # skipcq: BAN-B302


# --- extract -----------------------------------------------------------------------------------

def target_path(root: Path, name: str) -> Path:
    """Join an archive name onto root and refuse any escape from it."""
    root = root.resolve()
    path = (root / name.replace("\\", "/").lstrip("/")).resolve()
    if path != root and root not in path.parents:
        raise ValueError(f"archive entry escapes the output folder: {name!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def read_toc(data: bytes) -> tuple[int, list[tuple[str, str, bytes]]]:
    """Return the target's Python version (311 for 3.11) and the archive's (name, type, content)."""
    cookie = data.rfind(COOKIE_MAGIC)
    if cookie < 0:
        raise ValueError("no PyInstaller cookie found (not PyInstaller, or the magic was patched)")
    length, toc_offset, toc_length, version = struct.unpack("!IIII", data[cookie + 8:cookie + 24])
    start = cookie + COOKIE_SIZE - length
    toc = data[start + toc_offset:start + toc_offset + toc_length]
    entries, pos = [], 0
    while pos < len(toc):
        size, offset, packed, _, compressed, kind = struct.unpack("!IIIIBc", toc[pos:pos + 18])
        if size < 18:
            raise ValueError("damaged table of contents")
        name = toc[pos + 18:pos + size].rstrip(b"\0").decode("utf-8", "replace")
        blob = data[start + offset:start + offset + packed]
        entries.append((name, kind.decode("latin-1"), zlib.decompress(blob) if compressed else blob))
        pos += size
    return version, entries


def extract_pyz(blob: bytes, out: Path) -> int:
    header = blob[4:8] + bytes(12)
    toc = load_plain(blob[struct.unpack("!I", blob[8:12])[0]:])  # expected: names and offsets
    count = 0
    for name, (kind, offset, length) in (toc.items() if isinstance(toc, dict) else toc):
        if not length:  # namespace package
            continue
        try:
            body = zlib.decompress(blob[offset:offset + length])
        except zlib.error:
            print(f"skip {name}: not zlib (encrypted PYZ?)", file=sys.stderr)
            continue
        relative = name.replace(".", "/") + ("/__init__.pyc" if kind == 1 else ".pyc")
        target_path(out, relative).write_bytes(header + body)
        count += 1
    return count


def write_entry(out: Path, name: str, kind: str, blob: bytes, pyc_magic: bytes) -> None:
    """Write one archive entry; scripts and modules stored without a header get one."""
    if kind in "od":  # runtime options and dependency references carry no file
        return
    if kind in "smM":
        has_header = blob[2:4] == b"\r\n"
        target_path(out, name + ".pyc").write_bytes(blob if has_header else pyc_magic + bytes(12) + blob)
        if kind == "s":
            print("script", name)
        return
    target_path(out, name).write_bytes(blob)
    if kind == "z":
        print(f"{name}: {extract_pyz(blob, out / (name + '_extracted'))} modules")


def cmd_extract(args: argparse.Namespace) -> int:
    out = Path(args.outdir)
    version, entries = read_toc(Path(args.binary).read_bytes())
    pyz = next((blob for _, kind, blob in entries if kind == "z"), None)
    if pyz is None:
        raise ValueError("no PYZ archive inside, so the .pyc magic is unknown")
    print(f"target Python {version // 100 if version >= 100 else version // 10}."
          f"{version % 100 if version >= 100 else version % 10}, {len(entries)} entries")
    for name, kind, blob in entries:
        write_entry(out, name, kind, blob, pyz[4:8])
    return 0


# --- dump (xdis reads the .pyc as data; nothing is loaded into this interpreter) -----------------

def plain_scalar(value):
    """A constant that is not a container, as a built-in type."""
    if value is None or value is Ellipsis or type(value) in (bool, int, float, complex, str, bytes):
        return value
    for base in (int, float, complex, str, bytes):  # xdis wraps some constants in subclasses
        if isinstance(value, base):
            return base(value)
    print(f"warning: constant of type {type(value).__name__} kept as text", file=sys.stderr)
    return repr(value)


def plain_code(code):
    fields = {name: to_plain(getattr(code, name)) for name in CODE_FIELDS
              if getattr(code, name, None) is not None}
    fields["co_code"] = bytes(code.co_code)
    fields["co_consts"] = tuple(to_plain(item) for item in code.co_consts)
    return (CODE, fields)


def to_plain(value):
    """Turn an xdis code object or constant into marshal-friendly plain data."""
    if hasattr(value, "co_code"):
        return plain_code(value)
    if isinstance(value, (tuple, list)):
        return tuple(to_plain(item) for item in value)
    if isinstance(value, (frozenset, set)):
        return (FROZENSET, tuple(to_plain(item) for item in value))
    if isinstance(value, slice):
        return (SLICE, tuple(to_plain(item) for item in (value.start, value.stop, value.step)))
    return plain_scalar(value)


def load_foreign(path: Path):
    """Parse a .pyc with xdis' own reader.

    Not xdis.load.load_module: for a .pyc of the running version it calls `marshal.loads`, and a
    shuffled code object then crashes the interpreter.
    """
    from xdis.magics import magic2int
    from xdis.unmarshal import load_code

    with path.open("rb") as stream:
        header = stream.read(PYC_HEADER)
        if len(header) != PYC_HEADER:
            raise ValueError("too short to be a .pyc")
        return load_code(stream, magic2int(header[:4]), {})


def cmd_dump(args: argparse.Namespace) -> int:
    source = Path(args.source)
    files = sorted(source.rglob("*.pyc")) if source.is_dir() else [source]
    base = source if source.is_dir() else source.parent
    modules = {}
    for path in files:
        name = path.relative_to(base).with_suffix("").as_posix()
        try:
            modules[name] = to_plain(load_foreign(path))
        except Exception as exc:  # xdis raises many types on a damaged file; report it and go on
            print(f"skip {name}: {type(exc).__name__}: {exc}", file=sys.stderr)
    Path(args.output).write_bytes(marshal.dumps(modules, 2))
    print(f"dumped {len(modules)} of {len(files)} modules")
    return 0 if modules else 1


# --- remap (stock Python of the target's minor version) ------------------------------------------

def is_code(value) -> bool:
    return isinstance(value, tuple) and len(value) == 2 and value[0] == CODE


def vote(shuffled, real: types.CodeType, votes) -> None:
    """Pair the opcodes of two builds of the same function; skip a function whose length differs."""
    code = shuffled[1]["co_code"]
    if len(code) == len(real.co_code):
        for index in range(0, len(code), 2):
            votes[code[index]][real.co_code[index]] += 1
    children = [item for item in shuffled[1]["co_consts"] if is_code(item)]
    real_children = [item for item in real.co_consts if isinstance(item, types.CodeType)]
    if len(children) == len(real_children):
        for child, real_child in zip(children, real_children):
            vote(child, real_child, votes)


def learn_table(modules) -> tuple[dict[int, int], list[str]]:
    """Return {shuffled opcode: real opcode} and a list of reasons to distrust it."""
    votes = collections.defaultdict(collections.Counter)
    stdlib, used = Path(sysconfig.get_path("stdlib")), 0
    for name, tree in modules.items():
        for path in (stdlib / f"{name}.py", stdlib / name):
            if path.is_file():
                vote(tree, compile(path.read_bytes(), name, "exec", dont_inherit=True, optimize=0), votes)
                used += 1
                break
    problems, table = [], {}
    for shuffled, counter in sorted(votes.items()):
        real, hits = counter.most_common(1)[0]
        table[shuffled] = real
        if hits != sum(counter.values()):
            problems.append(f"opcode {shuffled}: {dict(counter.most_common(3))}")
    for real, count in collections.Counter(table.values()).items():
        if count > 1:
            problems.append(f"{count} shuffled opcodes map to {dis.opname[real]}")
    table.setdefault(0, 0)
    print(f"learned {len(table)} opcodes from {used} standard library modules")
    return table, problems


def rebuild_code(fields: dict, table: dict[int, int], unmapped: collections.Counter) -> types.CodeType:
    code = bytearray(fields["co_code"])
    for index in range(0, len(code), 2):
        if code[index] not in table:
            unmapped[code[index]] += 1
        code[index] = table.get(code[index], code[index])
    fields["co_code"] = bytes(code)
    fields["co_consts"] = tuple(rebuild(item, table, unmapped) for item in fields["co_consts"])
    template = compile("", "", "exec")
    if hasattr(template, "co_linetable"):
        fields.pop("co_lnotab", None)
    return template.replace(**{name: item for name, item in fields.items() if hasattr(template, name)})


def rebuild(value, table: dict[int, int], unmapped: collections.Counter):
    if is_code(value):
        return rebuild_code(dict(value[1]), table, unmapped)
    if isinstance(value, tuple) and len(value) == 2 and value[0] == FROZENSET:
        return frozenset(rebuild(item, table, unmapped) for item in value[1])
    if isinstance(value, tuple) and len(value) == 2 and value[0] == SLICE:
        return slice(*(rebuild(item, table, unmapped) for item in value[1]))
    if isinstance(value, tuple):
        return tuple(rebuild(item, table, unmapped) for item in value)
    return value


def cmd_remap(args: argparse.Namespace) -> int:
    out = Path(args.outdir)
    table, problems = learn_table(load_plain(Path(args.stdlib).read_bytes()))
    if len(table) < 2:
        print("no table: no module matched this Python's standard library", file=sys.stderr)
        return 1
    if all(shuffled == real for shuffled, real in table.items()):
        print("note: every opcode is already standard, so the opcodes are not the problem")
    unmapped = collections.Counter()
    for name, tree in load_plain(Path(args.target).read_bytes()).items():
        code = rebuild(tree, table, unmapped)
        with target_path(out, name + ".dis").open("w", encoding="utf-8") as stream:
            dis.dis(code, file=stream)
        target_path(out, name + ".pyc").write_bytes(
            importlib.util.MAGIC_NUMBER + bytes(12) + marshal.dumps(code))
        print("wrote", out / name)
    for problem in problems:
        print("ambiguous:", problem, file=sys.stderr)
    if unmapped:
        print("unmapped opcodes (left as they are, read those spots with care):", dict(unmapped), file=sys.stderr)
    return 2 if problems or unmapped else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, handler, arguments in (
        ("extract", cmd_extract, ("binary", "outdir")),
        ("dump", cmd_dump, ("source", "output")),
        ("remap", cmd_remap, ("stdlib", "target", "outdir")),
    ):
        command = commands.add_parser(name)
        command.set_defaults(handler=handler)
        for argument in arguments:
            command.add_argument(argument)
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except BAD_INPUT as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
