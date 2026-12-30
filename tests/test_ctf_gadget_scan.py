"""The gadget scanner must not report "no gadget" for a gadget it could not see."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rangekit.ctf.helpers import rdi_gadget_scan as scanner  # noqa: E402


def rows(*insns, func="f"):
    return [(0x1000 + n, mnem, ops, func) for n, (mnem, ops) in enumerate(insns)]


LOAD_DEST = ("mov", "rax,QWORD PTR [rdi]")
LOAD_VALUE = ("mov", "rdx,QWORD PTR [rdi+0x8]")
STORE = ("mov", "QWORD PTR [rax],rdx")
RET = ("ret", "")


def stores(insns):
    return scanner.scan_store(insns, "rdi", {0, 8}, 10, 40)


class StoreTests(unittest.TestCase):
    def test_a_null_check_does_not_hide_the_gadget(self) -> None:
        found = stores(rows(LOAD_DEST, LOAD_VALUE, ("test", "rax,rax"), ("cmp", "rdx,0x0"), STORE, RET))
        self.assertEqual(["DUAL"], [row.kind for row in found])
        self.assertTrue(scanner.is_clean(found[0]))

    def test_a_return_thunk_counts_as_ret(self) -> None:
        # the symbol's name differs between kernel builds
        for name in ("__x86_return_thunk", "__pi___x86_return_thunk", "srso_return_thunk"):
            with self.subTest(name=name):
                thunk = ("jmp", f"ffffffff81e00000 <{name}>")
                found = stores(rows(LOAD_DEST, LOAD_VALUE, STORE, thunk))
                self.assertTrue(scanner.is_clean(found[0]))
                self.assertFalse(found[0].branch)

    def test_ret_of_the_next_function_is_not_borrowed(self) -> None:
        insns = rows(LOAD_DEST, LOAD_VALUE, STORE, func="a") + rows(RET, func="b")
        self.assertIsNone(stores(insns)[0].ret_dist)

    def test_the_first_instruction_does_not_wrap_to_the_last(self) -> None:
        self.assertEqual([], stores(rows(STORE, RET, LOAD_DEST)))


class CopTests(unittest.TestCase):
    DISPATCH = (("mov", "rax,QWORD PTR [rdi]"), ("mov", "rdi,QWORD PTR [rdi+0x8]"))

    def scan(self, *tail):
        return scanner.scan_cop(rows(*self.DISPATCH, *tail), "rdi", {0, 8}, 40)

    def test_dispatcher_is_found(self) -> None:
        self.assertEqual(1, len(self.scan(("jmp", "rax"))))

    def test_a_retpoline_thunk_is_a_dispatch(self) -> None:
        for name in ("__x86_indirect_thunk_rax", "__pi___x86_indirect_thunk_rax"):
            with self.subTest(name=name):
                self.assertEqual(1, len(self.scan(("jmp", f"ffffffff81e00000 <{name}>"))))

    def test_a_call_or_a_new_source_value_ends_the_window(self) -> None:
        self.assertEqual([], self.scan(("call", "ffffffff81000000 <g>"), ("jmp", "rax")))
        self.assertEqual([], self.scan(("mov", "rdi,rbx"), ("jmp", "rax")))


class InputTests(unittest.TestCase):
    @staticmethod
    def run_main(text: str):
        with tempfile.TemporaryDirectory() as tmp:
            listing = Path(tmp, "vm.txt")
            listing.write_text(text, encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = scanner.main([str(listing)])
            return status, out.getvalue(), err.getvalue()

    def test_short_addresses_of_a_kernel_module_are_read(self) -> None:
        text = ("0000000000000000 <f>:\n"
                "   0:\t48 8b 07             \tmov    rax,QWORD PTR [rdi]\n"
                "   3:\t48 8b 57 08          \tmov    rdx,QWORD PTR [rdi+0x8]\n"
                "   7:\t48 89 10             \tmov    QWORD PTR [rax],rdx\n"
                "   a:\tc3                   \tret\n")
        status, out, _ = self.run_main(text)
        self.assertEqual(0, status)
        self.assertIn("DUAL candidates 1", out)

    def test_an_unreadable_listing_is_an_error_not_a_negative(self) -> None:
        status, out, err = self.run_main("nothing here\n")
        self.assertEqual(1, status)
        self.assertEqual("", out)
        self.assertIn("no instructions", err)


if __name__ == "__main__":
    unittest.main()
