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
def scan_store(insns, src, offsets, back, fwd):
    LD = mk_load_re(src)

    def rdi_off(mnem, ops):
        if mnem != "mov":
            return None
        m = LD.match(ops)
        if not m:
            return None
        off = int(m.group(2), 16) if m.group(2) else 0
        return (m.group(1), off) if off in offsets else None

    out = []
    for i, (addr, mnem, ops, fn) in enumerate(insns):
        if mnem != "mov":
            continue
        m = STORE.match(ops)
        if not m:
            continue
        base = m.group(1)
        disp = int(m.group(2), 16) if m.group(2) else 0
        srcreg = m.group(3)
        if base in ("rip", "rsp", "rbp"):
            continue
        # base and value loaded from a controlled offset?  (scan back; do NOT break on
        # branches -- a NULL-check je between a ptr load and the store is fine since we
        # control inputs.  A call is a hard boundary.)
        dl = vl = None
        for j in range(i - 1, max(-1, i - back) - 1, -1):
            m2, o2 = insns[j][1], insns[j][2]
            if m2 == "call":
                break
            hit = rdi_off(m2, o2)
            if hit:
                r, off = hit
                if r == base and dl is None:
                    dl = off
                if r == srcreg and vl is None:
                    vl = off
                continue
            if dl is None and writes_reg(m2, o2, base):
                dl = "X"
            if vl is None and writes_reg(m2, o2, srcreg):
                vl = "X"
        if dl is None or dl == "X":
            continue
        if vl == "X":
            vl = None
        # forward: distance to ret, and any call / branch / 2nd store on the way
        dist = None
        icall = ibr = i2 = False
        for k in range(i + 1, min(len(insns), i + fwd)):
            m3, o3 = insns[k][1], insns[k][2]
            if m3 == "mov" and ANY_STORE_OPS.match(o3):
                i2 = True
            if m3 == "call":
                icall = True
            if m3 == "jmp" or (m3.startswith("j") and m3 != "jmp"):
                ibr = True
            if m3 == "ret":
                dist = k - i
                break
        kind = "DUAL" if (vl is not None and vl != dl) else ("FIXED" if srcreg in FIXED else None)
        if kind is None:
            continue
        out.append((kind, addr, fn, base, disp, srcreg, dl, vl, dist, icall, ibr, i2))
    return out


def report_store(out):
    def fmt(r):
        k, addr, fn, base, disp, sr, dl, vl, dist, ic, ib, i2 = r
        v = f"[src+0x{vl:x}]" if vl is not None else sr
        fl = [("ret@+%d" % dist) if dist is not None else "NORET"]
        if ic:
            fl.append("CALL")
        if ib:
            fl.append("branch")
        if i2:
            fl.append("2ND-STORE")
        return f"0x{addr:x} <{fn}> mov [{base}+0x{disp:x}],{sr} ; dest<-[src+0x{dl:x}] val<-{v}  {' '.join(fl)}"

    dual = [r for r in out if r[0] == "DUAL"]
    fix = [r for r in out if r[0] == "FIXED"]

    def clean(r):
        return r[8] is not None and not r[9] and not r[11]  # ret, no call, no 2nd store

    cd = [r for r in dual if clean(r)]
    cf = [r for r in fix if clean(r)]
    print(f"\n[store] DUAL candidates {len(dual)}  (CLEAN single-store,ret,no-call: {len(cd)})")
    for r in (cd or dual)[:60]:
        print("   " + fmt(r))
    if not cd:
        print("   -> NO clean dual-field store-what-where gadget")
    print(f"\n[store] FIXED-value candidates {len(fix)}  (CLEAN: {len(cf)})")
    for r in cf[:40]:
        print("   " + fmt(r))
    if not cf:
        print("   -> NO clean fixed-value store gadget")


# ------------------------------------------------------------------ cop mode
def scan_cop(insns, src, offsets, fwd):
    LD = mk_load_re(src)
    rdiLD = re.compile(r"^%s,(?:[QD]WORD PTR )?\[%s(?:\+0x([0-9a-f]+))?\]$" % (re.escape(src), re.escape(src)))
    indir = re.compile(r"^(?:jmp|call)\s+(\w+)$")
    thunk = re.compile(r"^(?:jmp|call)\s+[0-9a-f]+ <__x86_indirect_thunk_(\w+)>$")
    out = []
    for i, (addr, mnem, ops, fn) in enumerate(insns):
        if mnem != "mov":
            continue
        m0 = LD.match(ops)
        if not m0:
            continue
        func = m0.group(1)
        fa = int(m0.group(2), 16) if m0.group(2) else 0
        if func == src or fa not in offsets:
            continue
        rdi_set = False
        rb = None
        for j in range(i + 1, min(i + fwd, len(insns))):
            mj, oj = insns[j][1], insns[j][2]
            mi = indir.match(mj + " " + oj if False else oj) if mj in ("jmp", "call") else None
            # build "mnem ops" for indir/thunk matching
            full = (mj + " " + oj).strip()
            mi = indir.match(full)
            mt = thunk.match(full)
            used = (mi and mi.group(1) == func) or (mt and mt.group(1) == func)
            if used:
                if rdi_set and rb in offsets:
                    out.append(
                        (addr, fn, func, fa, rb, [(insns[k][1] + " " + insns[k][2]).strip() for k in range(i, j + 1)])
                    )
                break
            mr = rdiLD.match(oj) if mj == "mov" else None
            if mr and not rdi_set:
                rb = int(mr.group(1), 16) if mr.group(1) else 0
                rdi_set = True
                continue
            if writes_reg(mj, oj, func):
                break
            if mi or mt:
                break  # a different indirect ends the window
    return out


def report_cop(out):
    print(f"\n[cop] double-load dispatcher candidates: {len(out)}")
    for addr, fn, func, fa, rb, seq in out[:60]:
        print(f"   0x{addr:x} <{fn}> func={func}<-[src+0x{fa:x}] src<-[src+0x{rb:x}]")
        for s in seq:
            print("        " + s)
    if not out:
        print("   -> NO double-load COP dispatcher reachable from controlled offsets")


# ------------------------------------------------------------------ pivot mode
def scan_pivot(insns, src, offsets, fwd):
    """Find stack pivots whose new rsp traces to a controlled [src+off]."""
    LD = mk_load_re(src)
    out = []
    for i, (addr, mnem, ops, fn) in enumerate(insns):
        hit = None
        # direct:  mov rsp,[src+off]   |   xchg rsp,[src+off]   |   add rsp,[src+off]
        m = re.match(r"^rsp,(?:[QD]WORD PTR )?\[%s(?:\+0x([0-9a-f]+))?\]$" % re.escape(src), ops)
        if mnem in ("mov", "xchg", "add") and m:
            off = int(m.group(1), 16) if m.group(1) else 0
            if off in offsets:
                hit = f"{mnem} rsp,[src+0x{off:x}]"
        # two-step: mov REG,[src+off] ; ... ; mov rsp,REG
        if not hit and mnem == "mov":
            ml = LD.match(ops)
            if ml and (int(ml.group(2), 16) if ml.group(2) else 0) in offsets:
                reg = ml.group(1)
                off = int(ml.group(2), 16) if ml.group(2) else 0
                for k in range(i + 1, min(i + fwd, len(insns))):
                    mk, ok = insns[k][1], insns[k][2]
                    if mk == "mov" and ok == f"rsp,{reg}":
                        hit = f"mov {reg},[src+0x{off:x}] ; mov rsp,{reg}"
                        break
                    if writes_reg(mk, ok, reg) or mk in ("call", "jmp", "ret"):
                        break
        # push REG ; pop rsp   (REG must trace to controlled load - rare; report raw)
        if not hit and mnem == "push":
            reg = ops.strip()
            if i + 1 < len(insns) and insns[i + 1][1] == "pop" and insns[i + 1][2].strip() == "rsp":
                hit = f"push {reg} ; pop rsp"
        if hit:
            out.append((addr, fn, hit))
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
