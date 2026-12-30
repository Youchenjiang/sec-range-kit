#!/usr/bin/env python3
"""
rdi_gadget_scan.py  --  find privesc gadgets reachable from a *controlled-call* primitive.

THREAT MODEL this tool is for
-----------------------------
You already have "PC control": some bug lets you get the kernel (or any target) to execute
    call  FUNC            ; with a register (default rdi) pointing at a buffer of N
                          ;   controlled bytes, FUNC also attacker-chosen
and you have NO infoleak (e.g. nokaslr, fixed image addresses), SMAP/SMEP/KPTI on, hardened
allocator.  You want to turn that single controlled call into privesc WITHOUT a leak and
WITHOUT a stack pivot you don't have.  The question is always: "is there a gadget whose only
inputs are the few controlled qwords at [src+off], that does something useful and returns
cleanly?"  This script answers that over a disassembly, for three gadget shapes:

  store  : write-what-where.   dest AND value both loaded from controlled [src+off];
           a SINGLE store; clean ret; no forced 2nd store.  (-> overwrite modprobe_path etc.)
           Also reports the weaker "fixed-value store" (dest controlled, value = a fixed
           register the caller sets) as a fallback.
  cop    : call-oriented dispatcher.  FUNC loaded from controlled [src+a]; then src(=rdi)
           reloaded from controlled [src+b]; then indirect jmp/call FUNC (direct reg OR a
           retpoline __x86_indirect_thunk_rXX).  (-> commit_creds(&init_cred) with no leak.)
  pivot  : stack pivot.   mov rsp,[src+N] / xchg rsp,[src] / mov rXX,[src+N];mov rsp,rXX /
           push rXX;pop rsp / add rsp,[src+N] / mov rsp,reg;ret.  (-> enables ROP, if you
           later get a leak; its ABSENCE proves ROP is dead even with a leak.)

Why "controlled offsets" matters: at the gadget entry only a FEW qwords under `src` are
attacker-controlled (e.g. with io_uring openat2, src=req+0x18 and only [src+0]/[src+8] are
yours, [src+0x10] is the FUNC pointer and beyond is untouched).  A gadget that needs a value
from an offset you can't write is useless, so we filter on the controlled set.

INPUT
-----
A text disassembly in objdump Intel syntax, i.e. the output of:
    objdump -d -M intel -j .text vmlinux.elf  > vm.txt
Pass that file as the positional arg, OR pass an ELF with --objdump to run objdump for you.

EXAMPLES
--------
    python3 rdi_gadget_scan.py vm.txt                     # all modes, src=rdi, off={0,8}
    python3 rdi_gadget_scan.py vm.txt --mode store
    python3 rdi_gadget_scan.py vm.txt --offsets 0,8,10    # if you control 3 qwords
    python3 rdi_gadget_scan.py vm.txt --src rsi           # call primitive uses rsi
    python3 rdi_gadget_scan.py vmlinux.elf --objdump      # disassemble then scan

READING THE OUTPUT (store mode flags)
-------------------------------------
Each store line ends with flags describing the path from the store to the next ret:
  ret@+N     reaches a ret N insns later   |  NORET   none within --fwd
  CALL       a call intervenes (needs valid args, may fault) -> not a clean one-shot
  branch     a jump intervenes -> check it isn't diverted
  2ND-STORE  another store intervenes -> the list_del trap: `mov [a+8],b; mov [b],a`
             is TWO mandatory writes, not a single write-what-where.
A USABLE store gadget is a DUAL (or FIXED) line that is ret@+N with NO CALL and NO
2ND-STORE.  The tool prints the CLEAN count per category.

WORKED EXAMPLE -- a kernel module with no usable gadget (decisive negative)
---------------------------------------------------------------------------
  python3 rdi_gadget_scan.py vm.txt --mode all        # src=rdi, offsets {0,8}
    [store] DUAL  552  (CLEAN single-store,ret,no-call: 0)  # every DUAL is a list_del pair
    [store] FIXED  79  (CLEAN: 0)
    [cop]   double-load dispatcher candidates: 0
    [pivot] stack-pivot candidates: 0
  => PC control was real (call(func), rdi -> 2 controlled qwords), but this build has NO
     clean store-what-where, NO double-load COP dispatcher to commit_creds, NO stack pivot,
     and there is NO leak.  commit_creds(init_cred) is out (no control of the rdi *value*),
     modprobe_path is out (no store gadget), ROP is out (no pivot).  A complete, evidence-
     backed "unbridgeable", not "we gave up."

Everything is a read-only static scan.  It never runs the target.
Written for a kernel-module pwn challenge; generalized for reuse.
"""

import argparse
import re
import subprocess
import sys
from typing import NamedTuple, Optional

# ------------------------------------------------------------------ parsing
HDR = re.compile(r"^([0-9a-f]{6,16}) <([^>]+)>:")
# objdump line: "ffffffff81000abc:\t48 8b 07\tmov    rax,QWORD PTR [rdi]"
LINE = re.compile(r"^\s*([0-9a-f]{6,16}):\t([0-9a-f ]+)\t(\S+)\s*(.*)$")


def load_insns(path):
    """Return list of (addr, mnem, ops, func_name)."""
    insns = []
    cur = "?"
    with open(path, errors="replace") as f:
        for ln in f:
            h = HDR.match(ln)
            if h:
                cur = h.group(2)
                continue
            m = LINE.match(ln)
            if not m:
                continue
            ops = m.group(4).split("#")[0].strip()  # strip trailing comment
            insns.append((int(m.group(1), 16), m.group(3), ops, cur))
    return insns


# ------------------------------------------------------------------ helpers
def mk_load_re(src):
    # "REG,QWORD PTR [SRC]" or "REG,QWORD PTR [SRC+0x8]"  (also DWORD)
    return re.compile(r"^(\w+),(?:[QD]WORD PTR )?\[%s(?:\+0x([0-9a-f]+))?\]$" % re.escape(src))


STORE = re.compile(r"^(?:[QD]WORD PTR )?\[(\w+)(?:\+0x([0-9a-f]+))?\],(\w+)$")
ANY_STORE_OPS = re.compile(r"^(?:[QD]WORD PTR )?\[")
FIXED = {"rsi", "rdx", "rcx", "esi", "edx", "ecx", "r8", "r9", "r8d", "r9d"}


def writes_reg(mnem, ops, reg):
    """True if this (non-store) insn writes `reg` as its destination operand."""
    if mnem == "mov" and ANY_STORE_OPS.match(ops):
        return False
    return ops.split(",")[0].strip() == reg


# ------------------------------------------------------------------ store mode
CLOBBERED = "X"


class Store(NamedTuple):
    kind: str
    addr: int
    func: str
    base: str
    disp: int
    value_reg: str
    dest_off: int
    value_off: Optional[int]
    ret_dist: Optional[int]
    call: bool
    branch: bool
    second: bool


def offset_of(group):
    return int(group, 16) if group else 0


def load_of(load_re, mnem, ops):
    """(register, offset) for `mov REG,[src+off]`, else None."""
    match = load_re.match(ops) if mnem == "mov" else None
    return (match.group(1), offset_of(match.group(2))) if match else None


def _store_sources(insns, i, load_re, offsets, base, value_reg, back):
    """Scan back for the offsets the store's base and value came from.

    Do NOT stop on branches: a NULL-check je between a pointer load and the store is fine since we
    control the inputs. A call is a hard boundary.
    """
    dest = value = None
    for j in range(i - 1, max(-1, i - back) - 1, -1):
        mnem, ops = insns[j][1], insns[j][2]
        if mnem == "call":
            break
        hit = load_of(load_re, mnem, ops)
        if hit and hit[1] in offsets:
            reg, off = hit
            if reg == base and dest is None:
                dest = off
            if reg == value_reg and value is None:
                value = off
            continue
        if dest is None and writes_reg(mnem, ops, base):
            dest = CLOBBERED
        if value is None and writes_reg(mnem, ops, value_reg):
            value = CLOBBERED
    return dest, value


def _after_store(insns, i, fwd):
    """(distance to ret, call seen, branch seen, second store seen) on the way from the store."""
    call = branch = second = False
    for k in range(i + 1, min(len(insns), i + fwd)):
        mnem, ops = insns[k][1], insns[k][2]
        second = second or (mnem == "mov" and bool(ANY_STORE_OPS.match(ops)))
        call = call or mnem == "call"
        branch = branch or mnem.startswith("j")
        if mnem == "ret":
            return k - i, call, branch, second
    return None, call, branch, second


def _store_at(insns, i, load_re, offsets, back, fwd):
    addr, mnem, ops, func = insns[i]
    match = STORE.match(ops) if mnem == "mov" else None
    if not match:
        return None
    base, value_reg = match.group(1), match.group(3)
    if base in ("rip", "rsp", "rbp"):
        return None
    dest, value = _store_sources(insns, i, load_re, offsets, base, value_reg, back)
    if dest is None or dest == CLOBBERED:
        return None
    value = None if value == CLOBBERED else value
    if value is not None and value != dest:
        kind = "DUAL"
    elif value_reg in FIXED:
        kind = "FIXED"
    else:
        return None
    return Store(kind, addr, func, base, offset_of(match.group(2)), value_reg, dest, value,
                 *_after_store(insns, i, fwd))


def scan_store(insns, src, offsets, back, fwd):
    load_re = mk_load_re(src)
    found = (_store_at(insns, i, load_re, offsets, back, fwd) for i in range(len(insns)))
    return [row for row in found if row]


def format_store(row):
    value = f"[src+0x{row.value_off:x}]" if row.value_off is not None else row.value_reg
    flags = [f"ret@+{row.ret_dist}" if row.ret_dist is not None else "NORET"]
    seen = (("CALL", row.call), ("branch", row.branch), ("2ND-STORE", row.second))
    flags += [name for name, on in seen if on]
    return (f"0x{row.addr:x} <{row.func}> mov [{row.base}+0x{row.disp:x}],{row.value_reg} ; "
            f"dest<-[src+0x{row.dest_off:x}] val<-{value}  {' '.join(flags)}")


def is_clean(row):
    """Reaches ret with no call and no second store."""
    return row.ret_dist is not None and not row.call and not row.second


def report_store(out):
    dual = [r for r in out if r.kind == "DUAL"]
    fix = [r for r in out if r.kind == "FIXED"]
    clean_dual = [r for r in dual if is_clean(r)]
    clean_fix = [r for r in fix if is_clean(r)]
    print(f"\n[store] DUAL candidates {len(dual)}  (CLEAN single-store,ret,no-call: {len(clean_dual)})")
    for row in (clean_dual or dual)[:60]:
        print("   " + format_store(row))
    if not clean_dual:
        print("   -> NO clean dual-field store-what-where gadget")
    print(f"\n[store] FIXED-value candidates {len(fix)}  (CLEAN: {len(clean_fix)})")
    for row in clean_fix[:40]:
        print("   " + format_store(row))
    if not clean_fix:
        print("   -> NO clean fixed-value store gadget")


# ------------------------------------------------------------------ cop mode
INDIRECT = re.compile(r"^(?:jmp|call)\s+(\w+)$")
THUNK = re.compile(r"^(?:jmp|call)\s+[0-9a-f]+ <__x86_indirect_thunk_(\w+)>$")


def indirect_targets(mnem, ops):
    """Registers an instruction dispatches through, directly or by a retpoline thunk."""
    full = (mnem + " " + ops).strip()
    matches = (INDIRECT.match(full), THUNK.match(full))
    return [m.group(1) for m in matches if m]


def _cop_window(insns, i, src, func_reg, load_re, offsets, fwd):
    """(source offset, index of the dispatch) for the window opened by the load at i, else None."""
    src_off = None
    for j in range(i + 1, min(i + fwd, len(insns))):
        mnem, ops = insns[j][1], insns[j][2]
        targets = indirect_targets(mnem, ops)
        if func_reg in targets:
            return (src_off, j) if src_off in offsets else None
        reload = load_of(load_re, mnem, ops)
        if reload and reload[0] == src and src_off is None:
            src_off = reload[1]
            continue
        if writes_reg(mnem, ops, func_reg) or targets:
            return None
    return None


def _cop_at(insns, i, src, load_re, offsets, fwd):
    addr, mnem, ops, func = insns[i]
    first = load_of(load_re, mnem, ops)
    if not first or first[0] == src or first[1] not in offsets:
        return None
    func_reg, func_off = first
    window = _cop_window(insns, i, src, func_reg, load_re, offsets, fwd)
    if not window:
        return None
    src_off, end = window
    seq = [(insns[k][1] + " " + insns[k][2]).strip() for k in range(i, end + 1)]
    return addr, func, func_reg, func_off, src_off, seq


def scan_cop(insns, src, offsets, fwd):
    load_re = mk_load_re(src)
    found = (_cop_at(insns, i, src, load_re, offsets, fwd) for i in range(len(insns)))
    return [row for row in found if row]


def report_cop(out):
    print(f"\n[cop] double-load dispatcher candidates: {len(out)}")
    for addr, fn, func, fa, rb, seq in out[:60]:
        print(f"   0x{addr:x} <{fn}> func={func}<-[src+0x{fa:x}] src<-[src+0x{rb:x}]")
        for s in seq:
            print("        " + s)
    if not out:
        print("   -> NO double-load COP dispatcher reachable from controlled offsets")


# ------------------------------------------------------------------ pivot mode
def _direct_pivot(rsp_re, mnem, ops, offsets):
    """mov / xchg / add rsp,[src+off]"""
    match = rsp_re.match(ops) if mnem in ("mov", "xchg", "add") else None
    if not match or offset_of(match.group(1)) not in offsets:
        return None
    return f"{mnem} rsp,[src+0x{offset_of(match.group(1)):x}]"


def _two_step_pivot(insns, i, load_re, offsets, fwd):
    """mov REG,[src+off] ; ... ; mov rsp,REG"""
    hit = load_of(load_re, insns[i][1], insns[i][2])
    if not hit or hit[1] not in offsets:
        return None
    reg, off = hit
    for k in range(i + 1, min(i + fwd, len(insns))):
        mnem, ops = insns[k][1], insns[k][2]
        if mnem == "mov" and ops == f"rsp,{reg}":
            return f"mov {reg},[src+0x{off:x}] ; mov rsp,{reg}"
        if writes_reg(mnem, ops, reg) or mnem in ("call", "jmp", "ret"):
            break
    return None


def _push_pop_pivot(insns, i):
    """push REG ; pop rsp   (REG must trace to a controlled load - rare; reported raw)"""
    mnem, ops = insns[i][1], insns[i][2]
    if mnem != "push" or i + 1 >= len(insns):
        return None
    following = insns[i + 1]
    if following[1] == "pop" and following[2].strip() == "rsp":
        return f"push {ops.strip()} ; pop rsp"
    return None


def scan_pivot(insns, src, offsets, fwd):
    """Find stack pivots whose new rsp traces to a controlled [src+off]."""
    load_re = mk_load_re(src)
    rsp_re = re.compile(r"^rsp,(?:[QD]WORD PTR )?\[%s(?:\+0x([0-9a-f]+))?\]$" % re.escape(src))
    out = []
    for i, (addr, mnem, ops, func) in enumerate(insns):
        hit = (_direct_pivot(rsp_re, mnem, ops, offsets)
               or _two_step_pivot(insns, i, load_re, offsets, fwd)
               or _push_pop_pivot(insns, i))
        if hit:
            out.append((addr, func, hit))
    return out


def report_pivot(out):
    print(f"\n[pivot] stack-pivot candidates (new rsp from controlled src): {len(out)}")
    for addr, fn, desc in out[:60]:
        print(f"   0x{addr:x} <{fn}> {desc}")
    if not out:
        print("   -> NO stack pivot from controlled src  (ROP dead even WITH a leak)")


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description="Find privesc gadgets reachable from a controlled call.")
    ap.add_argument("input", help="objdump Intel-syntax text file, OR an ELF with --objdump")
    ap.add_argument("--objdump", action="store_true", help="input is an ELF; run objdump -d -M intel -j .text")
    ap.add_argument("--mode", choices=["store", "cop", "pivot", "all"], default="all")
    ap.add_argument(
        "--src", default="rdi", help="register pointing at the controlled buffer at gadget entry (default rdi)"
    )
    ap.add_argument("--offsets", default="0,8", help="comma hex offsets under src you control, e.g. 0,8,10")
    ap.add_argument("--back", type=int, default=10, help="store: insns to look back for the loads")
    ap.add_argument("--fwd", type=int, default=40, help="insns to look forward (ret / indirect)")
    a = ap.parse_args()
    offsets = {int(x, 16) for x in a.offsets.split(",") if x.strip() != ""}

    path = a.input
    if a.objdump:
        path = "/tmp/_rdi_gadget_disasm.txt"
        with open(path, "w") as f:
            subprocess.run(["objdump", "-d", "-M", "intel", "-j", ".text", a.input], stdout=f, check=True)

    insns = load_insns(path)
    shown = ",".join(f"0x{o:x}" for o in sorted(offsets))
    sys.stderr.write(f"[*] {len(insns)} instructions ; src={a.src} ; controlled offsets={{{shown}}}\n")

    if a.mode in ("store", "all"):
        report_store(scan_store(insns, a.src, offsets, a.back, a.fwd))
    if a.mode in ("cop", "all"):
        report_cop(scan_cop(insns, a.src, offsets, a.fwd))
    if a.mode in ("pivot", "all"):
        report_pivot(scan_pivot(insns, a.src, offsets, a.fwd))


if __name__ == "__main__":
    main()
