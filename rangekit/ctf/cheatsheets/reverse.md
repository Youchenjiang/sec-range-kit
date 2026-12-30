# Reverse

## Triage

```bash
file chall ; checksec --file=chall        # arch, stripped?, protections
strings -n 6 chall | grep -iE 'flag|correct|wrong|key|pass'
ltrace ./chall ; strace -f ./chall       # library and system calls (strcmp often leaks the answer)
upx -d chall                             # "UPX!" in strings: unpack first
```

## Static

| Target | Tool |
|---|---|
| ELF / PE native | Ghidra (`ghidraRun`): decompile `main`, rename variables as you go |
| .NET (`file` says Mono/.Net assembly) | dnSpyEx: decompiles to C#, can edit and re-run |
| Java `.jar` / Android `.apk` | `jadx-gui` / unzip + `jd-gui` |
| Python `.pyc` / PyInstaller exe | `pyinstxtractor.py` then `pycdc` / `decompyle3` |
| PyInstaller, but even the bundled standard library decompiles to nonsense | shuffled opcodes: `rangekit/ctf/helpers/pyinst_remap.py` (extract, dump, remap; runs nothing from the target) |
| Quick look | `r2 -A chall` then `afl`, `pdf @ main`, `iz` (strings) |

## Dynamic (gdb + pwndbg)

```text
gdb ./chall
b *main+123     r     ni / si     x/32gx $rsp     x/s $rdi     finish     set $rax=0
```

## Common shapes

- Input checked byte by byte against a transformed constant: invert the transform in Python, or let z3 solve it:

```python
from z3 import BitVec, Solver, sat
flag = [BitVec(f"c{i}", 8) for i in range(32)]
s = Solver()
for c in flag: s.add(c >= 0x20, c < 0x7f)
# s.add(...) one constraint per check you read in the decompiler
if s.check() == sat: print(bytes(s.model()[c].as_long() for c in flag))
```

- Only input/output samples of a word function, no code: start with bit 0. Carries cannot reach it, so `+` and `-`
  act as XOR and `*` as AND, and the bit-0 formula shows which variables belong together. Then fit the upper bits
  one at a time. Try both polarities of the skeleton: an odd constant XORed on the outside flips bit 0, and a solver
  that assumes one polarity works on some instances and fails on others.
- XOR with a repeating key, ROT/Caesar, base64 with a custom alphabet: copy the table out of the binary.
- Anti-debug (`ptrace(PTRACE_TRACEME)`, `IsDebuggerPresent`): patch the jump in Ghidra or `set $rax=0` after the call.
- angr when the path is long but the check is pure computation (install it in the venv only when needed: `pip install angr`).

## Simplifying an obfuscated expression or netlist (MBA)

When the answer must fit an operator budget:

- **Read the budget first.** Split it into top level + repeated parts + leftovers, then count what one part can hold.
  A part over `n` variables needs `n-1` binary operators if each variable appears once (read-once). `2n-1` points to
  two read-once formulas over the same variables joined by one operator.
- **Simulate bit-parallel.** Feed random words through the netlist, one sample vector per net. Equal signatures mean
  the same function (merge them); flipping one input shows which nets depend on it.
- **Get each part's truth table** by driving its inputs with all-0 / all-ones words, after checking it is bitwise.
- **No disjoint decomposition does not mean the formula is big.** Two read-once formulas over the same variables
  usually cannot be split. Enumerate all read-once functions into a table and look up `f = A op B`
  (`B = f^A` for XOR; for AND / OR scan the supersets / subsets of `f`). For 8 variables with `& | ^` the table has
  tens of millions of entries and several GB: build it before connecting to a timed service.
- **Do not count on exact synthesis** (SAT / z3) or budgeted top-down search for 8 variables and about 14 operators:
  the time grows several-fold per extra operator.
- **Verify before sending:** evaluate your expression and the original on fresh random inputs.

## Lua 5.1 bytecode (`file` says "Lua bytecode, version 5.1")

```bash
python3 -I rangekit/ctf/helpers/lua51vm.py chunk.luac check 1 2 3   # run main, then call the global "check"
```

- No Lua install needed; [the helper](../helpers/lua51vm.py) also takes a permuted opcode map (`VM(opmap=...)`).
- A table of 38 bytes beside the code may be Lua's own `luaP_opmodes` in the new opcode order: match it against the stock table to recover most of the permutation, then settle equal entries (ADD, SUB, MUL, ...) with known inputs and outputs.

## Home-made formats and protocols

- Read every field of every protocol frame before deciding where the data lives: examples, hashes and timeouts often sit beside the blob, not inside it.
- Write "ruled out" only after a positive control: plant the answer and check that the same script finds it.
- For a home-made container, stop guessing standard ciphers after a short round and look for structure: a u16 table with one `0xffff` and all other values distinct and below the block count is a next-block index; values that rise by a constant step are a position constant mixed into an index.
