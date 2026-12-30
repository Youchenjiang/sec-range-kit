"""The PyInstaller helper unpacks an archive safely and recovers a shuffled opcode table."""
import contextlib
import io
import marshal
import random
import struct
import sys
import tempfile
import types
import unittest
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rangekit.ctf.helpers import pyinst_remap  # noqa: E402

SOURCE = "def add(a, b=2):\n    return [a + b + i for i in range(3)]\nRESULT = add(1)\n"


def shuffle_tree(tree, table):
    fields = dict(tree[1])
    fields["co_code"] = bytes(table[byte] if i % 2 == 0 else byte for i, byte in enumerate(fields["co_code"]))
    fields["co_consts"] = tuple(shuffle_tree(item, table) if pyinst_remap.is_code(item) else item
                                for item in fields["co_consts"])
    return (tree[0], fields)


def quiet(function, *args):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as errors:
        return function(*args), errors.getvalue()


def make_archive(name=b"main"):
    """A minimal PyInstaller file: one script and a PYZ with one module."""
    script = zlib.compress(marshal.dumps(compile("x = 1", "main", "exec")))
    module = zlib.compress(marshal.dumps(compile("y = 1", "mod", "exec")))
    head = b"PYZ\0" + b"\xa7\x0d\x0d\x0a"
    pyz = head + struct.pack("!I", 12 + len(module)) + module
    pyz += marshal.dumps([("pkg.mod", (0, 12, len(module)))])
    toc, body = b"", b""
    for entry, kind, blob, packed in ((name, b"s", script, 1), (b"PYZ.pyz", b"z", pyz, 0)):
        entry += b"\0"
        toc += struct.pack("!IIIIBc", 18 + len(entry), len(body), len(blob), len(blob), packed, kind) + entry
        body += blob
    length = len(body) + len(toc) + pyinst_remap.COOKIE_SIZE
    cookie = pyinst_remap.COOKIE_MAGIC + struct.pack("!IIII", length, len(body), len(toc), 311) + bytes(64)
    return b"\x7fELF stub" + body + toc + cookie


class PyinstRemapTests(unittest.TestCase):
    def test_shuffled_opcodes_are_restored(self) -> None:
        numbers = list(range(1, 256))
        random.Random(7).shuffle(numbers)
        table = dict(enumerate([0, *numbers]))
        stdlib = Path(pyinst_remap.sysconfig.get_path("stdlib"))
        modules = {}
        for name in ("argparse", "ast", "bisect", "copy", "difflib", "inspect", "pprint", "random"):
            code = compile((stdlib / f"{name}.py").read_bytes(), name, "exec", dont_inherit=True, optimize=0)
            modules[name] = shuffle_tree(pyinst_remap.to_plain(code), table)
        (learned, problems), _ = quiet(pyinst_remap.learn_table, modules)
        self.assertEqual([], problems)

        original = compile(SOURCE, "chall", "exec")
        shuffled = shuffle_tree(pyinst_remap.to_plain(original), table)
        unmapped = pyinst_remap.collections.Counter()
        restored = pyinst_remap.rebuild(shuffled, learned, unmapped)
        self.assertIsInstance(restored, types.CodeType)
        self.assertEqual({}, dict(unmapped))
        self.assertEqual(original.co_code, restored.co_code)
        namespace = {}
        exec(restored, namespace)  # our own source, compiled above  # NOSONAR  # skipcq: PYL-W0122
        self.assertEqual([3, 4, 5], namespace["RESULT"])

    def test_dump_never_loads_the_pyc_into_this_interpreter(self) -> None:
        # xdis.load.load_module calls marshal.loads for the running version, which crashes on shuffled code
        seen = []

        def load_code(stream, magic, _objects):
            seen.append((magic, stream.read()))
            return "plain constant"

        stubs = {"xdis": types.ModuleType("xdis"), "xdis.magics": types.ModuleType("xdis.magics"),
                 "xdis.unmarshal": types.ModuleType("xdis.unmarshal")}
        stubs["xdis.magics"].magic2int = lambda magic: magic
        stubs["xdis.unmarshal"].load_code = load_code
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sys.modules, stubs):
            source = Path(tmp, "main.pyc")
            source.write_bytes(b"\xa7\x0d\x0d\x0a" + bytes(12) + b"body")
            status, _ = quiet(pyinst_remap.main, ["dump", str(source), str(Path(tmp, "main.dat"))])
        self.assertEqual(0, status)
        self.assertEqual([(b"\xa7\x0d\x0d\x0a", b"body")], seen)

    def test_extract_writes_scripts_and_modules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            binary, out = Path(tmp, "chall"), Path(tmp, "out")
            binary.write_bytes(make_archive())
            status, _ = quiet(pyinst_remap.main, ["extract", str(binary), str(out)])
            self.assertEqual(0, status)
            self.assertEqual(b"\xa7\x0d\x0d\x0a", (out / "main.pyc").read_bytes()[:4])
            self.assertTrue((out / "PYZ.pyz_extracted" / "pkg" / "mod.pyc").is_file())

    def test_extract_refuses_path_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp, "chall")
            binary.write_bytes(make_archive(b"../../evil"))
            status, errors = quiet(pyinst_remap.main, ["extract", str(binary), str(Path(tmp, "a", "out"))])
            self.assertEqual(1, status)
            self.assertIn("escapes", errors)
            self.assertEqual([], list(Path(tmp).rglob("evil*")))

    def test_damaged_input_is_reported_not_raised(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp, "chall")
            binary.write_bytes(pyinst_remap.COOKIE_MAGIC + b"\x00\x01")  # cut off inside the cookie
            status, errors = quiet(pyinst_remap.main, ["extract", str(binary), str(Path(tmp, "out"))])
            self.assertEqual(1, status)
            self.assertIn("error:", errors)


if __name__ == "__main__":
    unittest.main()
