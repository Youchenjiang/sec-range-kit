# Misc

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
