"""The Lua 5.1 VM helper, on chunks assembled here (no Lua compiler is needed)."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rangekit" / "ctf" / "helpers"))

import lua51vm as L  # noqa: E402


def abc(op, a, b=0, c=0):
    return op | (a << 6) | (c << 14) | (b << 23)


def abx(op, a, bx):
    return op | (a << 6) | (bx << 14)


def asbx(op, a, sbx):
    return abx(op, a, sbx + L.SBX0)


def k(index):
    """Constant index as an RK operand."""
    return 256 + index


def proto(code, consts=(), protos=(), np=0, nups=0, ms=16):
    out = struct.pack("<Q", 0) + struct.pack("<II", 0, 0) + bytes([nups, np, 0, ms])
    out += struct.pack("<I", len(code)) + b"".join(struct.pack("<I", i) for i in code)
    out += struct.pack("<I", len(consts))
    for c in consts:
        if isinstance(c, str):
            out += bytes([4]) + struct.pack("<Q", len(c) + 1) + c.encode("latin-1") + b"\0"
        else:
            out += bytes([3]) + struct.pack("<d", c)
    out += struct.pack("<I", len(protos)) + b"".join(protos)
    return out + struct.pack("<III", 0, 0, 0)


def chunk(body):
    return L.LUA_HDR + body


def run(body, *args, **kwargs):
    vm = L.VM(**kwargs)
    return L.as_int_list(vm.call(vm.load(chunk(body)), [float(a) for a in args]))


# sum = 0; for i = 1, n do sum = sum + i end; return sum
SUM = proto(
    [abx(L.LOADK, 1, 0), abx(L.LOADK, 2, 1), abc(L.MOVE, 3, 0), abx(L.LOADK, 4, 1), asbx(L.FORPREP, 2, 1),
     abc(L.ADD, 1, 1, 5), asbx(L.FORLOOP, 2, -2), abc(L.RETURN, 1, 2), abc(L.RETURN, 0, 1)],
    consts=(0.0, 1.0), np=1)


class Lua51VmTests(unittest.TestCase):
    def test_numeric_for_loop(self):
        self.assertEqual([55], run(SUM, 10))

    def test_comparison_and_jump(self):
        # if a < b then return b else return a
        body = proto([abc(L.LT, 0, 0, 1), asbx(L.JMP, 0, 1), abc(L.RETURN, 1, 2), abc(L.RETURN, 0, 2)], np=2)
        self.assertEqual([9], run(body, 4, 9))
        self.assertEqual([7], run(body, 7, 3))

    def test_closure_keeps_its_upvalue(self):
        inner = proto([abc(L.GETUPVAL, 0, 0), abc(L.ADD, 0, 0, k(0)), abc(L.SETUPVAL, 0, 0),
                       abc(L.RETURN, 0, 2)], consts=(1.0,), nups=1)
        # local n = 5; local f = closure; f(); return f()
        body = proto([abx(L.LOADK, 0, 0), abx(L.CLOSURE, 1, 0), abc(L.MOVE, 0, 0), abc(L.MOVE, 2, 1),
                      abc(L.CALL, 2, 1, 1), abc(L.MOVE, 2, 1), abc(L.CALL, 2, 1, 2), abc(L.RETURN, 2, 2)],
                     consts=(5.0,), protos=(inner,))
        self.assertEqual([7], run(body))

    def test_table_and_setlist(self):
        body = proto([abc(L.NEWTABLE, 0, 3), abx(L.LOADK, 1, 0), abx(L.LOADK, 2, 1), abc(L.SETLIST, 0, 2, 1),
                      abc(L.LEN, 1, 0), abc(L.GETTABLE, 2, 0, k(2)), abc(L.RETURN, 1, 3)],
                     consts=(30.0, 40.0, 2.0))
        self.assertEqual([2, 40], run(body))

    def test_permuted_opcodes_run_with_the_matching_map(self):
        perm = list(range(38))[::-1]  # stock opcode -> opcode in the file
        body = proto([abc(perm[L.ADD], 2, 0, 1), abc(perm[L.RETURN], 2, 2)], np=2)
        opmap = [perm.index(i) for i in range(38)]
        self.assertEqual([13], run(body, 6, 7, opmap=opmap))

    def test_undecided_opcode_asks_for_a_decision(self):
        opmap = list(range(64))
        opmap[L.ADD] = None
        body = proto([abc(L.ADD, 2, 0, 1)], np=2)
        with self.assertRaises(L.NeedDecision) as caught:
            run(body, 1, 2, opmap=opmap)
        self.assertEqual(L.ADD, caught.exception.key)

    def test_step_budget_stops_a_loop(self):
        body = proto([asbx(L.JMP, 0, -1)])
        with self.assertRaises(L.LuaError):
            run(body, max_steps=100)

    def test_bad_header_is_rejected(self):
        with self.assertRaises(ValueError):
            L.parse_chunk(b"\x1bLua\x54" + b"\0" * 20)


if __name__ == "__main__":
    unittest.main()
