#!/usr/bin/env python3
"""Run stock or opcode-permuted Lua 5.1 bytecode without a Lua install (standard library only).

For reversing challenges that ship luac chunks: call the functions on chosen inputs, or search for a
permuted opcode map by trying maps against known input and output pairs.

Chunk format: little endian, int 4, size_t 8, instruction 4, number double.

  * vm.opmap maps the 6-bit opcode in the file to the stock opcode (0..37); identity by default.
  * opmap[op] = None raises NeedDecision(op) when that opcode runs, so a search only has to decide
    the opcodes that are really executed.
  * A step budget and a call depth limit raise LuaError: wrong maps often loop forever.
Numbers are Python floats, strings are Python str (latin-1). The standard library is a subset.

usage: python3 -I lua51vm.py CHUNK.luac [FUNCTION [NUMBER ...]]
"""

import functools
import math
import struct
import sys

_PC_RANGE = "pc out of range"
_BAD_UPVALUE = "bad upvalue index"

OPN = (
    "MOVE LOADK LOADBOOL LOADNIL GETUPVAL GETGLOBAL GETTABLE SETGLOBAL SETUPVAL SETTABLE "
    "NEWTABLE SELF ADD SUB MUL DIV MOD POW UNM NOT LEN CONCAT JMP EQ LT LE TEST TESTSET CALL "
    "TAILCALL RETURN FORLOOP FORPREP TFORLOOP SETLIST CLOSE CLOSURE VARARG"
).split()
OPI = {n: i for i, n in enumerate(OPN)}
(
    MOVE,
    LOADK,
    LOADBOOL,
    LOADNIL,
    GETUPVAL,
    GETGLOBAL,
    GETTABLE,
    SETGLOBAL,
    SETUPVAL,
    SETTABLE,
    NEWTABLE,
    SELF,
    ADD,
    SUB,
    MUL,
    DIV,
    MOD,
    POW,
    UNM,
    NOT,
    LEN,
    CONCAT,
    JMP,
    EQ,
    LT,
    LE,
    TEST,
    TESTSET,
    CALL,
    TAILCALL,
    RETURN,
    FORLOOP,
    FORPREP,
    TFORLOOP,
    SETLIST,
    CLOSE,
    CLOSURE,
    VARARG,
) = range(38)
SBX0 = 131071
LFIELDS_PER_FLUSH = 50
LUA_HDR = bytes([0x1B, 0x4C, 0x75, 0x61, 0x51, 0, 1, 4, 8, 4, 8, 0])


class LuaError(Exception):
    def __init__(self, msg, value=None):
        Exception.__init__(self, msg)
        self.value = value if value is not None else msg


class NeedDecision(Exception):
    """raised when an instruction whose key has no opcode assigned yet is executed"""

    def __init__(self, key):
        Exception.__init__(self, key)
        self.key = key


# ----------------------------------------------------------------------------- chunk parsing
class Proto:
    __slots__ = ("src", "ld", "lld", "nups", "np", "va", "ms", "raw", "code", "k", "p", "pid", "upn")

    def __init__(self):
        self.src = None
        self.ld = None
        self.lld = None
        self.nups = None
        self.np = None
        self.va = None
        self.ms = None
        self.raw = None
        self.code = None
        self.k = None
        self.p = None
        self.pid = None
        self.upn = None


def decode_ins(c, key=None):
    return (
        (c & 63) if key is None else key,
        (c >> 6) & 255,
        (c >> 23) & 511,
        (c >> 14) & 511,
        c >> 14,
        (c >> 14) - SBX0,
    )


class _Reader:
    """Sequential little-endian reader over a Lua 5.1 chunk."""

    def __init__(self, data, pos=0):
        self.d = data
        self.pos = pos
        self.count = 0

    def u8(self):
        v = self.d[self.pos]
        self.pos += 1
        return v

    def u32(self):
        v = struct.unpack_from("<I", self.d, self.pos)[0]
        self.pos += 4
        return v

    def u64(self):
        v = struct.unpack_from("<Q", self.d, self.pos)[0]
        self.pos += 8
        return v

    def f64(self):
        v = struct.unpack_from("<d", self.d, self.pos)[0]
        self.pos += 8
        return v

    def s(self):
        n = self.u64()
        if n == 0:
            return None
        v = self.d[self.pos : self.pos + n - 1].decode("latin-1")
        self.pos += n
        return v

    def constant(self):
        kind = self.u8()
        if kind == 0:
            return None
        if kind == 1:
            return bool(self.u8())
        if kind == 3:
            return self.f64()
        if kind == 4:
            return self.s()
        raise ValueError(f"constant type {kind}")

    def proto(self):
        p = Proto()
        p.pid = self.count
        self.count += 1
        p.src = self.s()
        p.ld = self.u32()
        p.lld = self.u32()
        p.nups = self.u8()
        p.np = self.u8()
        p.va = self.u8()
        p.ms = self.u8()
        p.raw = [self.u32() for _ in range(self.u32())]
        p.code = [decode_ins(c) for c in p.raw]
        p.k = [self.constant() for _ in range(self.u32())]
        p.p = [self.proto() for _ in range(self.u32())]
        for _ in range(self.u32()):
            self.u32()  # lineinfo
        for _ in range(self.u32()):
            self.s()
            self.u32()
            self.u32()  # locvars
        p.upn = [self.s() for _ in range(self.u32())]
        return p


def parse_chunk(d):
    if d[:12] != LUA_HDR:
        raise ValueError(f"not a stock Lua 5.1 chunk header: {d[:12].hex()}")
    reader = _Reader(d, 12)
    root = reader.proto()
    if reader.pos != len(d):
        raise ValueError(f"trailing bytes in chunk: {reader.pos} of {len(d)}")
    return root


def protos(p):
    yield p
    for q in p.p:
        yield from protos(q)


# ----------------------------------------------------------------------------- values
class _BoolKey:
    __slots__ = ("v",)

    def __init__(self, v):
        self.v = v

    def __hash__(self):
        return hash(("bool", self.v))

    def __eq__(self, o):
        return isinstance(o, _BoolKey) and o.v == self.v


_TRUE_K, _FALSE_K = _BoolKey(True), _BoolKey(False)


def _key(k):
    t = type(k)
    if t is float:
        return k
    if t is bool:
        return _TRUE_K if k else _FALSE_K
    if t is int:
        return float(k)
    return k


def _unkey(k):
    return k.v if isinstance(k, _BoolKey) else k


class LuaTable:
    __slots__ = ("h", "mt")

    def __init__(self):
        self.h = {}
        self.mt = None

    def get(self, k):
        return self.h.get(_key(k))

    def set(self, k, v):
        if k is None:
            raise LuaError("table index is nil")
        if isinstance(k, float) and math.isnan(k):
            raise LuaError("table index is NaN")
        kk = _key(k)
        if v is None:
            self.h.pop(kk, None)
        else:
            self.h[kk] = v

    def length(self):
        h = self.h
        n = 0
        while (n + 1.0) in h:
            n += 1
        return n

    def next(self, k):
        keys = list(self.h.keys())
        if k is None:
            i = 0
        else:
            try:
                i = keys.index(_key(k)) + 1
            except ValueError:
                raise LuaError("invalid key to next")
        if i >= len(keys):
            return None, None
        kk = keys[i]
        return _unkey(kk), self.h[kk]


class UpVal:
    __slots__ = ("regs", "idx", "value", "open")

    def __init__(self, regs, idx):
        self.regs = regs
        self.idx = idx
        self.open = True
        self.value = None

    def get(self):
        return self.regs[self.idx] if self.open else self.value

    def set(self, v):
        if self.open:
            self.regs[self.idx] = v
        else:
            self.value = v

    def close(self):
        self.value = self.regs[self.idx]
        self.open = False
        self.regs = None


class LuaFunction:
    __slots__ = ("p", "ups", "env")

    def __init__(self, p, ups, env):
        self.p = p
        self.ups = ups
        self.env = env


class PyFunction:
    __slots__ = ("f", "name")

    def __init__(self, f, name):
        self.f = f
        self.name = name


def ltype(v):
    if v is None:
        return "nil"
    t = type(v)
    if t is bool:
        return "boolean"
    if t is float or t is int:
        return "number"
    if t is str:
        return "string"
    if t is LuaTable:
        return "table"
    if t is LuaFunction or t is PyFunction:
        return "function"
    return "userdata"


def fmt_num(x):
    if math.isnan(x):
        return "nan" if math.copysign(1, x) > 0 else "-nan"
    if x == math.inf:
        return "inf"
    if x == -math.inf:
        return "-inf"
    if x == int(x) and abs(x) < 1e15:
        return str(int(x))
    return f"{x:.14g}"


def tostr(v):
    t = type(v)
    if t is str:
        return v
    if t is float or t is int:
        return fmt_num(float(v))
    if v is None:
        return "nil"
    if t is bool:
        return "true" if v else "false"
    return f"{ltype(v)}: 0x{id(v) & 0xFFFFFFFF:08x}"


def str2num(s):
    s2 = s.strip()
    try:
        if s2.lower().startswith(("0x", "-0x", "+0x")):
            return float(int(s2, 16))
        if s2.lower().lstrip("+-") in ("inf", "nan", "infinity"):
            return None
        return float(s2)
    except ValueError:
        return None


def tonum(v):
    t = type(v)
    if t is float:
        return v
    if t is int:
        return float(v)
    if t is str:
        return str2num(v)
    return None


def num_mod(a, b):
    if b == 0:
        return math.nan
    try:
        return a - math.floor(a / b) * b
    except (OverflowError, ValueError):
        return math.nan


def num_pow(a, b):
    try:
        return math.pow(a, b)
    except OverflowError:
        return math.inf if (a > 0 or (b == int(b) and int(b) % 2 == 0)) else -math.inf
    except ValueError:
        return math.nan


def num_div(a, b):
    try:
        return a / b
    except ZeroDivisionError:
        if a == 0 or math.isnan(a):
            return math.nan
        return math.copysign(math.inf, a) * math.copysign(1, b)


def arith_num(op, x, y):
    if op == ADD:
        return x + y
    if op == SUB:
        return x - y
    if op == MUL:
        return x * y
    if op == DIV:
        return num_div(x, y)
    if op == MOD:
        return num_mod(x, y)
    if op == POW:
        return num_pow(x, y)
    return -x


ARITH_EV = {ADD: "__add", SUB: "__sub", MUL: "__mul", DIV: "__div", MOD: "__mod", POW: "__pow"}


def truthy(v):
    return not (v is None or v is False)


# ----------------------------------------------------------------------------- VM
class VM:
    def __init__(self, opmap=None, max_steps=2_000_000, max_depth=180, log_calls=False, stdout=None):
        self.opmap = list(range(256)) if opmap is None else opmap
        self.steps = 0
        self.max_steps = max_steps
        self.max_depth = max_depth
        self.depth = 0
        self.log_calls = log_calls
        self.call_log = []  # (closure, args, results)
        self.out = stdout if stdout is not None else []
        self.G = make_globals(self)
        self.string_mt = LuaTable()
        self.string_mt.set("__index", self.G.get("string"))
        self.hook = None  # optional: hook(vm, proto, pc, ins, R) before each instr

    # -- metatables
    def getmt(self, v):
        if type(v) is LuaTable:
            return v.mt
        if type(v) is str:
            return self.string_mt
        return None

    def metamethod(self, v, ev):
        mt = self.getmt(v)
        return None if mt is None else mt.get(ev)

    def _index_step(self, t, k):
        """One step of a table read: (True, value) when finished, else (False, handler to follow)."""
        if type(t) is LuaTable:
            v = t.h.get(_key(k)) if k is not None else None
            if v is not None:
                return True, v
            mt = t.mt
            h = None if mt is None else mt.get("__index")
            if h is None:
                return True, None
            return False, h
        h = self.metamethod(t, "__index")
        if h is None:
            raise LuaError(f"attempt to index a {ltype(t)} value")
        return False, h

    def index(self, t, k):
        for _ in range(100):
            done, h = self._index_step(t, k)
            if done:
                return h
            if type(h) in (LuaFunction, PyFunction):
                r = self.call(h, [t, k])
                return r[0] if r else None
            t = h
        raise LuaError("loop in gettable")

    def _newindex_handler(self, t, k):
        """The __newindex handler to follow, or None when t takes the value itself."""
        if type(t) is LuaTable:
            mt = t.mt
            if mt is None or t.h.get(_key(k)) is not None:
                return None
            return mt.get("__newindex")
        h = self.metamethod(t, "__newindex")
        if h is None:
            raise LuaError(f"attempt to index a {ltype(t)} value")
        return h

    def setindex(self, t, k, v):
        for _ in range(100):
            h = self._newindex_handler(t, k)
            if h is None:
                t.set(k, v)
                return
            if type(h) in (LuaFunction, PyFunction):
                self.call(h, [t, k, v])
                return
            t = h
        raise LuaError("loop in settable")

    def arith(self, op, a, b):
        x = tonum(a)
        y = tonum(b)
        if x is not None and y is not None:
            return arith_num(op, x, y)
        ev = ARITH_EV.get(op, "__unm")
        h = self.metamethod(a, ev) or self.metamethod(b, ev)
        if h is None:
            bad = b if x is not None else a
            raise LuaError(f"attempt to perform arithmetic on a {ltype(bad)} value")
        r = self.call(h, [a, b])
        return r[0] if r else None

    @staticmethod
    def raw_equal(a, b):
        ta, tb = type(a), type(b)
        if ta is not tb:
            return False
        if ta is LuaTable or ta is LuaFunction or ta is PyFunction:
            return a is b
        return a == b

    def equal(self, a, b):
        if self.raw_equal(a, b):
            return True
        if type(a) is LuaTable and type(b) is LuaTable:
            h1 = self.metamethod(a, "__eq")
            h2 = self.metamethod(b, "__eq")
            if h1 is not None and h1 is h2:
                r = self.call(h1, [a, b])
                return bool(r and truthy(r[0]))
        return False

    def _shared_metamethod(self, a, b, event):
        """The metamethod for event when both operands have the same one, else None."""
        h = self.metamethod(a, event)
        return h if h is not None and h is self.metamethod(b, event) else None

    def less(self, a, b, op):
        ta, tb = type(a), type(b)
        if (ta is float and tb is float) or (ta is str and tb is str):
            return a < b if op == LT else a <= b
        if ta is not tb:
            raise LuaError(f"attempt to compare {ltype(a)} with {ltype(b)}")
        h = self._shared_metamethod(a, b, "__lt" if op == LT else "__le")
        if h is not None:
            r = self.call(h, [a, b])
            return bool(r and truthy(r[0]))
        if op == LE:
            h = self._shared_metamethod(a, b, "__lt")
            if h is not None:
                r = self.call(h, [b, a])
                return not (r and truthy(r[0]))
        raise LuaError(f"attempt to compare two {ltype(a)} values")

    @staticmethod
    def length(v):
        if type(v) is str:
            return float(len(v))
        if type(v) is LuaTable:
            return float(v.length())
        raise LuaError(f"attempt to get length of a {ltype(v)} value")

    def _concat_pair(self, v, acc):
        if type(v) in (str, float) and type(acc) in (str, float):
            return tostr(v) + tostr(acc)
        h = self.metamethod(v, "__concat") or self.metamethod(acc, "__concat")
        if h is None:
            bad = v if type(v) not in (str, float) else acc
            raise LuaError(f"attempt to concatenate a {ltype(bad)} value")
        r = self.call(h, [v, acc])
        return r[0] if r else None

    def concat(self, vals):
        acc = vals[-1]
        for v in reversed(vals[:-1]):
            acc = self._concat_pair(v, acc)
        return acc

    # -- calls
    def call(self, f, args):
        tf = type(f)
        if tf is LuaFunction:
            return self.execute(f, args)
        if tf is PyFunction:
            return f.f(args)
        h = self.metamethod(f, "__call")
        if h is None:
            raise LuaError(f"attempt to call a {ltype(f)} value")
        return self.call(h, [f] + list(args))

    def load(self, chunk_bytes_or_proto):
        p = chunk_bytes_or_proto
        if isinstance(p, (bytes, bytearray)):
            p = parse_chunk(bytes(p))
        return LuaFunction(p, [], self.G)

    def execute(self, cl, args):
        self.depth += 1
        if self.depth > self.max_depth:
            self.depth -= 1
            raise LuaError("stack overflow")
        try:
            res = self._run(cl, args)
        finally:
            self.depth -= 1
        if self.log_calls:
            self.call_log.append((cl, list(args), list(res)))
        return res

    def _run(self, cl, args):  # skipcq: PY-R1000 -- one opcode dispatch loop; splitting it would slow the VM  # NOSONAR
        p = cl.p
        code = p.code
        K = p.k
        ups = cl.ups
        opmap = self.opmap
        np_ = p.np
        R = [None] * (max(p.ms, np_) + 2)
        n = min(len(args), np_)
        R[:n] = args[:n]
        varargs = list(args[np_:]) if p.va else []
        openups = {}
        top = 0
        pc = 0
        ncode = len(code)
        max_steps = self.max_steps
        arith = self.arith
        hook = self.hook

        def ensure(sz):
            if sz > len(R):
                R.extend([None] * (sz - len(R)))

        def close_from(a):
            for i in [i for i in openups if i >= a]:
                openups.pop(i).close()

        while True:
            if pc >= ncode or pc < 0:
                raise LuaError(_PC_RANGE)
            ins = code[pc]
            if hook is not None:
                hook(self, p, pc, ins, R)
            pc += 1
            self.steps += 1
            if self.steps > max_steps:
                raise LuaError("step budget exceeded")
            op = opmap[ins[0]]
            if op is None:
                raise NeedDecision(ins[0])
            a = ins[1]
            if op == MOVE:
                R[a] = R[ins[2]]
            elif ADD <= op <= POW:
                b = ins[2]
                c = ins[3]
                x = K[b - 256] if b >= 256 else R[b]
                y = K[c - 256] if c >= 256 else R[c]
                if type(x) is float and type(y) is float:
                    if op == ADD:
                        R[a] = x + y
                    elif op == MOD:
                        if y == 0:
                            R[a] = math.nan
                        else:
                            try:
                                R[a] = x - math.floor(x / y) * y
                            except (OverflowError, ValueError):
                                R[a] = math.nan
                    elif op == MUL:
                        R[a] = x * y
                    elif op == SUB:
                        R[a] = x - y
                    elif op == DIV:
                        R[a] = num_div(x, y)
                    else:
                        R[a] = num_pow(x, y)
                else:
                    R[a] = arith(op, x, y)
            elif op == LOADK:
                if ins[4] >= len(K):
                    raise LuaError("bad constant index")
                R[a] = K[ins[4]]
            elif op == GETTABLE:
                c = ins[3]
                t = R[ins[2]]
                kk = K[c - 256] if c >= 256 else R[c]
                if type(t) is LuaTable and t.mt is None:
                    R[a] = t.h.get(_key(kk)) if kk is not None else None
                else:
                    R[a] = self.index(t, kk)
            elif op == SETTABLE:
                b = ins[2]
                c = ins[3]
                self.setindex(R[a], K[b - 256] if b >= 256 else R[b], K[c - 256] if c >= 256 else R[c])
            elif op == GETUPVAL:
                if ins[2] >= len(ups):
                    raise LuaError(_BAD_UPVALUE)
                R[a] = ups[ins[2]].get()
            elif op == SETUPVAL:
                if ins[2] >= len(ups):
                    raise LuaError(_BAD_UPVALUE)
                ups[ins[2]].set(R[a])
            elif op == GETGLOBAL:
                kk = K[ins[4]] if ins[4] < len(K) else None
                if type(kk) is not str:
                    raise LuaError("GETGLOBAL with non-string key")
                R[a] = self.index(cl.env, kk)
            elif op == SETGLOBAL:
                kk = K[ins[4]] if ins[4] < len(K) else None
                if type(kk) is not str:
                    raise LuaError("SETGLOBAL with non-string key")
                self.setindex(cl.env, kk, R[a])
            elif op == LOADBOOL:
                R[a] = bool(ins[2])
                if ins[3]:
                    pc += 1
            elif op == LOADNIL:
                for i in range(a, ins[2] + 1):
                    R[i] = None
            elif op == NEWTABLE:
                R[a] = LuaTable()
            elif op == SELF:
                c = ins[3]
                obj = R[ins[2]]
                R[a + 1] = obj
                R[a] = self.index(obj, K[c - 256] if c >= 256 else R[c])
            elif op == UNM:
                x = R[ins[2]]
                R[a] = -x if type(x) is float else arith(UNM, x, x)
            elif op == NOT:
                x = R[ins[2]]
                R[a] = x is None or x is False
            elif op == LEN:
                R[a] = self.length(R[ins[2]])
            elif op == CONCAT:
                R[a] = self.concat(R[ins[2] : ins[3] + 1])
            elif op == JMP:
                pc += ins[5]
            elif op in (EQ, LT, LE):
                b = ins[2]
                c = ins[3]
                x = K[b - 256] if b >= 256 else R[b]
                y = K[c - 256] if c >= 256 else R[c]
                res = self.equal(x, y) if op == EQ else self.less(x, y, op)
                if pc >= ncode:
                    raise LuaError(_PC_RANGE)
                if res == bool(a):
                    pc += code[pc][5] + 1
                else:
                    pc += 1
            elif op == TEST:
                x = R[a]
                if pc >= ncode:
                    raise LuaError(_PC_RANGE)
                if (x is None or x is False) != bool(ins[3]):
                    pc += code[pc][5] + 1
                else:
                    pc += 1
            elif op == TESTSET:
                x = R[ins[2]]
                if pc >= ncode:
                    raise LuaError(_PC_RANGE)
                if (x is None or x is False) != bool(ins[3]):
                    R[a] = x
                    pc += code[pc][5] + 1
                else:
                    pc += 1
            elif op in (CALL, TAILCALL):
                b = ins[2]
                nargs = (b - 1) if b else (top - a - 1)
                if nargs < 0:
                    raise LuaError("bad arg count")
                ensure(a + 1 + nargs)
                f = R[a]
                cargs = R[a + 1 : a + 1 + nargs]
                rets = self.call(f, cargs)
                if op == TAILCALL:
                    close_from(0)
                    return list(rets)
                c = ins[3]
                if c == 0:
                    ensure(a + len(rets) + 1)
                    R[a : a + len(rets)] = rets
                    top = a + len(rets)
                else:
                    ensure(a + c - 1)
                    for i in range(c - 1):
                        R[a + i] = rets[i] if i < len(rets) else None
            elif op == RETURN:
                b = ins[2]
                if b == 0:
                    rets = R[a:top]
                else:
                    ensure(a + b - 1)
                    rets = R[a : a + b - 1]
                if openups:
                    close_from(0)
                return rets
            elif op == FORLOOP:
                step = R[a + 2]
                idx = R[a] + step
                limit = R[a + 1]
                if (idx <= limit) if step > 0 else (limit <= idx):
                    pc += ins[5]
                    R[a] = idx
                    R[a + 3] = idx
            elif op == FORPREP:
                init = tonum(R[a])
                limit = tonum(R[a + 1])
                step = tonum(R[a + 2])
                if init is None:
                    raise LuaError("'for' initial value must be a number")
                if limit is None:
                    raise LuaError("'for' limit must be a number")
                if step is None:
                    raise LuaError("'for' step must be a number")
                R[a] = init - step
                R[a + 1] = limit
                R[a + 2] = step
                pc += ins[5]
            elif op == TFORLOOP:
                c = ins[3]
                ensure(a + 3 + c + 1)
                rets = list(self.call(R[a], [R[a + 1], R[a + 2]]))
                for i in range(c):
                    R[a + 3 + i] = rets[i] if i < len(rets) else None
                if R[a + 3] is not None:
                    R[a + 2] = R[a + 3]
                    if pc >= ncode:
                        raise LuaError(_PC_RANGE)
                    pc += code[pc][5] + 1
                else:
                    pc += 1
            elif op == SETLIST:
                b = ins[2]
                c = ins[3]
                if c == 0:
                    if pc >= ncode:
                        raise LuaError(_PC_RANGE)
                    c = p.raw[pc]
                    pc += 1
                nn = b if b else (top - a - 1)
                t = R[a]
                if type(t) is not LuaTable:
                    raise LuaError("SETLIST on non-table")
                base = (c - 1) * LFIELDS_PER_FLUSH
                ensure(a + nn + 1)
                for i in range(1, nn + 1):
                    t.set(float(base + i), R[a + i])
            elif op == CLOSE:
                close_from(a)
            elif op == CLOSURE:
                bx = ins[4]
                if bx >= len(p.p):
                    raise LuaError("bad proto index")
                np2 = p.p[bx]
                nu = []
                for _ in range(np2.nups):
                    if pc >= ncode:
                        raise LuaError(_PC_RANGE)
                    pi = code[pc]
                    pc += 1
                    pop = opmap[pi[0]]
                    if pop is None:
                        raise NeedDecision(pi[0])
                    if pop == MOVE:
                        idx = pi[2]
                        ensure(idx + 1)
                        uv = openups.get(idx)
                        if uv is None:
                            uv = UpVal(R, idx)
                            openups[idx] = uv
                        nu.append(uv)
                    elif pop == GETUPVAL:
                        if pi[2] >= len(ups):
                            raise LuaError(_BAD_UPVALUE)
                        nu.append(ups[pi[2]])
                    else:
                        raise LuaError("bad closure pseudo-instruction")
                R[a] = LuaFunction(np2, nu, cl.env)
            elif op == VARARG:
                b = ins[2]
                if not p.va:
                    raise LuaError("VARARG in non-vararg function")
                if b == 0:
                    ensure(a + len(varargs) + 1)
                    R[a : a + len(varargs)] = varargs
                    top = a + len(varargs)
                else:
                    ensure(a + b - 1)
                    for i in range(b - 1):
                        R[a + i] = varargs[i] if i < len(varargs) else None
            else:
                raise LuaError(f"invalid opcode {op!r}")


# stdlib (subset)
def make_globals(vm):  # skipcq: PY-R1000 -- flat table of stdlib functions  # NOSONAR
    G = LuaTable()

    def reg(t, name, fn):
        t.set(name, PyFunction(fn, name))

    def arg(a, i, default=None):
        return a[i] if i < len(a) else default

    def numarg(a, i, fname):
        v = tonum(arg(a, i))
        if v is None:
            raise LuaError(f"bad argument #{i + 1} to '{fname}' (number expected, got {ltype(arg(a, i))})")
        return v

    def l_print(a):
        vm.out.append("\t".join(tostr(x) for x in a))
        return []

    def l_assert(a):
        if not a or not truthy(a[0]):
            raise LuaError("assertion failed!" if len(a) < 2 else tostr(a[1]))
        return list(a)

    def l_error(a):
        raise LuaError("error: " + tostr(arg(a, 0)), arg(a, 0))

    def l_pcall(a):
        if not a:
            raise LuaError("bad argument #1 to 'pcall'")
        try:
            return [True] + list(vm.call(a[0], list(a[1:])))
        except LuaError as e:
            return [False, e.value]

    def l_select(a):
        n = arg(a, 0)
        if n == "#":
            return [float(len(a) - 1)]
        n = int(numarg(a, 0, "select"))
        if n < 0:
            n = len(a) + n
        if n <= 0:
            raise LuaError("bad argument #1 to 'select' (index out of range)")
        return list(a[n:])

    def l_unpack(a):
        t = arg(a, 0)
        i = int(tonum(arg(a, 1)) or 1)
        j = arg(a, 2)
        j = int(tonum(j)) if j is not None else t.length()
        return [t.get(float(x)) for x in range(i, j + 1)]

    def l_next(a):
        k, v = arg(a, 0).next(arg(a, 1))
        return [k, v] if k is not None else [None]

    nextf = PyFunction(l_next, "next")

    def l_pairs(a):
        t = arg(a, 0)
        if type(t) is not LuaTable:
            raise LuaError("bad argument #1 to 'pairs' (table expected)")
        return [nextf, t, None]

    def ipairs_aux(a):
        i = arg(a, 1) + 1.0
        v = vm.index(arg(a, 0), i)
        return [i, v] if v is not None else [None]

    ipf = PyFunction(ipairs_aux, "ipairs_aux")

    def l_tonumber(a):
        v = arg(a, 0)
        base = arg(a, 1)
        if base is not None and int(base) != 10:
            try:
                return [float(int(tostr(v).strip(), int(base)))]
            except ValueError:
                return [None]
        return [tonum(v)]

    def l_setmt(a):
        t = arg(a, 0)
        t.mt = arg(a, 1)
        return [t]

    def l_getmt(a):
        mt = vm.getmt(arg(a, 0))
        if mt is not None and mt.get("__metatable") is not None:
            return [mt.get("__metatable")]
        return [mt]

    reg(G, "print", l_print)
    reg(G, "assert", l_assert)
    reg(G, "error", l_error)
    reg(G, "pcall", l_pcall)
    reg(G, "select", l_select)
    reg(G, "unpack", l_unpack)
    reg(G, "next", l_next)
    reg(G, "pairs", l_pairs)
    reg(G, "ipairs", lambda a: [ipf, arg(a, 0), 0.0])
    reg(G, "type", lambda a: [ltype(arg(a, 0))])
    reg(G, "tostring", lambda a: [tostr(arg(a, 0))])
    reg(G, "tonumber", l_tonumber)
    reg(G, "setmetatable", l_setmt)
    reg(G, "getmetatable", l_getmt)
    reg(G, "rawget", lambda a: [arg(a, 0).get(arg(a, 1))])
    reg(G, "rawset", lambda a: (arg(a, 0).set(arg(a, 1), arg(a, 2)), [arg(a, 0)])[1])
    reg(G, "rawequal", lambda a: [vm.raw_equal(arg(a, 0), arg(a, 1))])
    G.set("_G", G)
    G.set("_VERSION", "Lua 5.1")

    M = LuaTable()
    G.set("math", M)

    def m1(fn, name):
        def f(a):
            try:
                return [float(fn(numarg(a, 0, name)))]
            except (OverflowError, ValueError):
                return [math.nan]

        reg(M, name, f)

    def l_floor(a):
        x = numarg(a, 0, "floor")
        try:
            return [float(math.floor(x))]
        except (OverflowError, ValueError):
            return [x]

    def l_ceil(a):
        x = numarg(a, 0, "ceil")
        try:
            return [float(math.ceil(x))]
        except (OverflowError, ValueError):
            return [x]

    reg(M, "floor", l_floor)
    reg(M, "ceil", l_ceil)
    m1(abs, "abs")
    m1(math.sqrt, "sqrt")
    m1(math.sin, "sin")
    m1(math.cos, "cos")
    m1(math.tan, "tan")
    m1(math.exp, "exp")
    m1(math.log10, "log10")
    m1(math.asin, "asin")
    m1(math.acos, "acos")
    m1(math.atan, "atan")
    m1(math.degrees, "deg")
    m1(math.radians, "rad")
    reg(M, "log", lambda a: [math.log(numarg(a, 0, "log"))])
    reg(M, "fmod", lambda a: [math.fmod(numarg(a, 0, "fmod"), numarg(a, 1, "fmod"))])
    reg(M, "pow", lambda a: [num_pow(numarg(a, 0, "pow"), numarg(a, 1, "pow"))])
    reg(M, "atan2", lambda a: [math.atan2(numarg(a, 0, "atan2"), numarg(a, 1, "atan2"))])
    reg(M, "max", lambda a: [max(numarg(a, i, "max") for i in range(len(a)))])
    reg(M, "min", lambda a: [min(numarg(a, i, "min") for i in range(len(a)))])

    def l_modf(a):
        fp, ip = math.modf(numarg(a, 0, "modf"))
        return [float(ip), fp]

    reg(M, "modf", l_modf)
    M.set("pi", math.pi)
    M.set("huge", math.inf)

    def l_random(a):
        raise LuaError("math.random used: nondeterministic program (not supported)")

    reg(M, "random", l_random)
    reg(M, "randomseed", lambda a: [])

    S = LuaTable()
    G.set("string", S)

    def sidx(n, ln):
        n = int(n)
        return ln + n + 1 if n < 0 else n

    def l_sub(a):
        s = tostr(arg(a, 0))
        ln = len(s)
        i = max(sidx(tonum(arg(a, 1, 1.0)), ln), 1)
        j = min(sidx(tonum(arg(a, 2, -1.0)), ln), ln)
        return [s[i - 1 : j] if i <= j else ""]

    def l_byte(a):
        s = tostr(arg(a, 0))
        ln = len(s)
        i = sidx(tonum(arg(a, 1, 1.0)), ln)
        j = sidx(tonum(arg(a, 2, float(i))), ln)
        i = max(i, 1)
        j = min(j, ln)
        return [float(ord(c)) for c in s[i - 1 : j]]

    def l_format(a):
        fmt = tostr(arg(a, 0))
        out = []
        i = 0
        ai = 1
        while i < len(fmt):
            ch = fmt[i]
            if ch != "%":
                out.append(ch)
                i += 1
                continue
            j = i + 1
            while j < len(fmt) and fmt[j] in "-+ #0123456789.":
                j += 1
            spec = fmt[i : j + 1]
            conv = fmt[j] if j < len(fmt) else ""
            i = j + 1
            if conv == "%":
                out.append("%")
                continue
            v = arg(a, ai)
            ai += 1
            if conv in "di":
                out.append(spec % int(tonum(v)))
            elif conv == "c":
                out.append(chr(int(tonum(v))))
            elif conv in "xXo":
                out.append(spec % int(tonum(v)))
            elif conv in "eEfgG":
                out.append(spec % tonum(v))
            elif conv == "s":
                out.append(spec % tostr(v))
            elif conv == "q":
                escaped = tostr(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
                out.append(f'"{escaped}"')
            else:
                raise LuaError("invalid format option")
        return ["".join(out)]

    reg(S, "sub", l_sub)
    reg(S, "byte", l_byte)
    reg(S, "format", l_format)
    reg(S, "char", lambda a: ["".join(chr(int(numarg(a, i, "char"))) for i in range(len(a)))])
    reg(S, "rep", lambda a: [tostr(arg(a, 0)) * max(0, int(numarg(a, 1, "rep")))])
    reg(S, "len", lambda a: [float(len(tostr(arg(a, 0))))])
    reg(S, "upper", lambda a: [tostr(arg(a, 0)).upper()])
    reg(S, "lower", lambda a: [tostr(arg(a, 0)).lower()])
    reg(S, "reverse", lambda a: [tostr(arg(a, 0))[::-1]])

    T = LuaTable()
    G.set("table", T)

    def l_insert(a):
        t = arg(a, 0)
        n = t.length()
        if len(a) == 2:
            t.set(float(n + 1), a[1])
        else:
            pos = int(numarg(a, 1, "insert"))
            for i in range(n, pos - 1, -1):
                t.set(float(i + 1), t.get(float(i)))
            t.set(float(pos), a[2])
        return []

    def l_remove(a):
        t = arg(a, 0)
        n = t.length()
        if n == 0:
            return [None]
        pos = int(tonum(arg(a, 1, float(n))))
        v = t.get(float(pos))
        for i in range(pos, n):
            t.set(float(i), t.get(float(i + 1)))
        t.set(float(n), None)
        return [v]

    def l_tconcat(a):
        t = arg(a, 0)
        sep = tostr(arg(a, 1, ""))
        i = int(tonum(arg(a, 2, 1.0)))
        j = arg(a, 3)
        j = int(tonum(j)) if j is not None else t.length()
        return [sep.join(tostr(t.get(float(x))) for x in range(i, j + 1))]

    def l_sort(a):
        t = arg(a, 0)
        n = t.length()
        cmp = arg(a, 1)
        vals = [t.get(float(i)) for i in range(1, n + 1)]

        def c(x, y):
            if cmp is not None:
                r = vm.call(cmp, [x, y])
                if r and truthy(r[0]):
                    return -1
                r = vm.call(cmp, [y, x])
                return 1 if r and truthy(r[0]) else 0
            if vm.less(x, y, LT):
                return -1
            return 1 if vm.less(y, x, LT) else 0

        vals.sort(key=functools.cmp_to_key(c))
        for i, v in enumerate(vals):
            t.set(float(i + 1), v)
        return []

    reg(T, "insert", l_insert)
    reg(T, "remove", l_remove)
    reg(T, "concat", l_tconcat)
    reg(T, "sort", l_sort)
    reg(T, "getn", lambda a: [float(arg(a, 0).length())])

    def u32(v):
        return int(numarg([v], 0, "bit")) & 0xFFFFFFFF

    def s32(x):
        x &= 0xFFFFFFFF
        return float(x - (1 << 32) if x & 0x80000000 else x)

    for name, conv in (("bit", s32), ("bit32", lambda x: float(x & 0xFFFFFFFF))):
        tbl = LuaTable()
        G.set(name, tbl)

        def mk(fn, conv=conv):
            return lambda a: [conv(fn([u32(x) for x in a]))]

        reg(tbl, "band", mk(lambda v: functools.reduce(lambda x, y: x & y, v, 0xFFFFFFFF)))
        reg(tbl, "bor", mk(lambda v: functools.reduce(lambda x, y: x | y, v, 0)))
        reg(tbl, "bxor", mk(lambda v: functools.reduce(lambda x, y: x ^ y, v, 0)))
        reg(tbl, "bnot", mk(lambda v: ~v[0]))
        reg(tbl, "lshift", mk(lambda v: v[0] << (v[1] & 31)))
        reg(tbl, "rshift", mk(lambda v: v[0] >> (v[1] & 31)))
        reg(tbl, "arshift", mk(lambda v: ((v[0] - (1 << 32) if v[0] & 0x80000000 else v[0]) >> (v[1] & 31))))
    return G


def as_int_list(vals):
    return [int(v) if type(v) is float and math.isfinite(v) and v == int(v) else v for v in vals]


def run_main(vm, chunk):
    """Run the main chunk; return (results, {name: value} of the globals it created)."""
    before = set(vm.G.h.keys())
    res = vm.execute(vm.load(chunk), [])
    return res, {k: v for k, v in vm.G.h.items() if k not in before}


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    # The path is the tool's input on the command line: it reads the user's own chunk file, nothing is served.
    with open(argv[0], "rb") as fh:  # NOSONAR
        chunk = parse_chunk(fh.read())
    vm = VM()
    res, new = run_main(vm, chunk)
    print("main returned", as_int_list(res), "new globals", sorted(map(str, new)))
    if len(argv) > 1:
        fn = vm.G.get(argv[1])
        if fn is None:
            raise LuaError(f"no global named {argv[1]}")
        print(as_int_list(vm.call(fn, [float(x) for x in argv[2:]])))
    for line in vm.out:
        print("[lua print]", line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
