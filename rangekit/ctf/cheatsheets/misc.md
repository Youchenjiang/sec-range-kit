# Misc

## Custom VM / emulator sandbox escape

A hand-rolled CPU emulator (RISC-V, custom bytecode, whatever) with a real OS inside: look first for a
missing *upper* bound in the MMU/page-walk code (`pa < RAM_BASE` checked, `pa >= RAM_BASE + RAM_SIZE` not)
— a one-directional, arbitrarily-far OOB read/write into the **host** process's own memory. The flag is
usually readable only by that host process, so the goal is host code execution or a host-side read, not
just a guest root shell.

**Leak the host address space without any host-side access**, using only the guest OOB primitive:
1. Read a pointer the host's own allocator already wrote near a reachable boundary (e.g. glibc's
   `heap_info->ar_ptr` self-reference, or any other self-referencing struct) to get one real host address
   for free, with no leak needed.
2. Chase one more pointer from there (e.g. `malloc_state.next`) to reach a **libc global** (`main_arena`).
   Compute `libc_base = main_arena_addr - KNOWN_OFFSET`, where `KNOWN_OFFSET` is a **fixed constant for
   that exact libc build** (same Docker image/package version as the target) — verify it is actually
   constant across several fresh connections before trusting it (it is: ASLR moves the whole libc image,
   not its internal layout).
3. The same trick composes: `other_lib_base = libc_base + KNOWN_OFFSET_2` (e.g. libpython's base, or any
   other co-loaded library) if that relative offset is also constant — it usually is, since the dynamic
   linker loads everything in one deterministic pass.

**Blind control-flow hijack when you can't attach a debugger to the host** (the real, remote target):
find a thread whose wake condition you fully control (e.g. a thread blocked in `read()` on the very socket
you're connected through — sending any byte wakes it) and whose stack is inside the OOB-reachable range.
You don't need its *exact* current `$rsp`:
- The in-memory **return-address value** a blocked library call will resume at is *also* often a fixed
  offset from a library base (same reasoning as above) — compute the expected value and don't rely on a
  single hardcoded stack address to find it.
- The stack pointer itself drifts a little between repeated calls to the same blocked function (observed:
  tens to low hundreds of bytes within one connection), and its offset from a library base can land on one
  of a handful of **discrete** values across fresh connections (an ASLR granularity effect, not a smooth
  distribution) rather than one true constant — measure it across ~10 fresh connections before trusting a
  single guess. A measured 80/20 split across two offsets 1 MiB apart is normal; write to **both**
  candidates rather than picking one.
- Overwrite the return-address slot with a **`ret`-sled** (repeat a single bare `ret` gadget across a
  window, e.g. 480×8 bytes, followed by the real ROP chain) instead of one exact address — this absorbs
  the stack-pointer drift without needing to hit the one right byte.
- Add a cheap, guest-observable validity check before writing anything destructive (e.g. assert a known
  low-bits pattern on a leaked pointer; `return` a distinct negative code otherwise) so a bad/unlucky
  connection fails loudly (visible as a non-zero exit code on the console you already control) instead of
  silently corrupting memory or hanging.

**Pitfall**: if the primitive goes through a single "remap this physical range" style call (`ioremap_prot`
or similar) rather than normal per-instruction memory access, test whether it is reliable **beyond one
page (4 KiB)** before depending on a large one-shot mapping — a multi-page window silently returned wrong
data in testing while several separate single-page windows were reliable. Prefer a handful of small,
targeted mappings over one big speculative one, and budget total "powerful" calls per module (3-5 or so)
if you've seen more calls stall the guest.

## Encodings and esoteric

- CyberChef (offline copy from `ctf_windows_gui.ps1`): **Magic** first, then stack operations.
- Esoteric languages: Brainfuck (`+-<>[].,`), Ook, Whitespace, Piet (image of colour blocks), Malbolge.
- Unicode tricks: zero-width characters (`cat -A`, `python3 -c "print(open('x').read().encode('unicode_escape'))"`), homoglyphs.

## Jails

| Jail | Escape ideas |
|---|---|
| Python `eval`/`exec` with filters | `__import__('os').system('sh')`, `().__class__.__base__.__subclasses__()`, `breakpoint()`, unicode-normalised names (`ｅval`) |
| bash restricted | `vi` / `less` `:!sh`, `$0`, globbing `/???/??t /???/???g*` |

## Interactive services

```python
from pwn import remote
io = remote("host", 1337)
while True:                          # e.g. answer 100 maths questions
    line = io.recvline(timeout=5)
    if not line: break
    print(line)
    # parse, compute, io.sendline(str(answer).encode())
```

## OSINT-flavoured

- Reverse image search (Google Lens, Yandex), EXIF GPS (`exiftool -n -GPS* x.jpg`), Wayback Machine, username search across sites.
- Geolocation: with no EXIF GPS, read the text in the picture first (venue names, form footers, notices); it can name the place without any image search.
- Coordinate flags cut to N decimals: compute both the rounded and the truncated value, do not assume rounding (truncation was the accepted one the one time this was tested). Compare two or three public map sources for the pin.

## Archives

```bash
7z l x.zip ; zipinfo x.zip              # names, methods (ZipCrypto vs AES)
john: zip2john x.zip > h ; john h --wordlist=rockyou.txt
bkcrack -C x.zip -c known.txt -P known.zip -p known.txt   # ZipCrypto + known plaintext
```

## Browser mini-game auto-bot (survive/dodge-style games)

Grid-search pattern for a per-frame hook that picks a "safe" spot on screen:

1. Discretize the play area into a grid (~14×18 is enough). For each candidate cell, count overlapping hazards
   (circle/rect checks against each hazard's known shape) using a shrinking safety margin across passes
   (`[mg, mg*0.5, 0]`) until at least one zero-danger cell is found.
2. **Weight distance by a speed budget, don't hard-exclude it**: `budget = minTTL_of_most_urgent_hazard * max_speed`.
   Cells farther than budget get a distance penalty, not elimination — otherwise the bot can pick an "ideal" cell it
   can't physically reach in time.
3. **Never freeze.** If no zero-danger cell exists at any margin, fall back to the cell with the *lowest* danger
   count (tie-break by distance) instead of standing still — reduces exposure, doesn't guarantee survival but beats
   guaranteed death.
4. When fully safe, idle-recenter toward the middle of the play area (a few % per frame) to preserve escape options
   for the next wave, instead of staying wherever the last dodge left you.

**Timing-lag trap**: if your hook runs once per frame *before* the game's own update (so you always read last frame's
state, ~1 frame stale), prefer a **static/conservative exclusion zone** (e.g. treat a moving hazard's whole sweep
path as dangerous for its whole active duration) over **precisely tracking its instantaneous position every frame**.
The "more accurate" per-frame tracking looks better in theory but accumulates the 1-frame lag error over the whole
sweep and can perform *worse* in practice (died faster in testing: 37s vs. 156s on the same hazard type) — verify any
"more precise" rewrite with an actual timed run before trusting it, not just code review against the source.
