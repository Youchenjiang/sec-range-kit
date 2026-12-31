# Pwn: from a restricted read/write to code execution

For targets where the bug gives a read or write with conditions (a JIT or interpreter bug in a script engine, a
type-checked slot, a write that also changes its neighbours) and the usual tools are missing (no typed arrays, no
big integers, W^X, Full RELRO, ASLR). The sections follow the order of the work.

## 1. Write the gate table before the exploit

A restricted primitive has preconditions ("the byte before the target must be 0 or 3") and side effects ("sets the
qword below to 3"). Most crashes in such an exploit come from using it where a precondition was never checked.

| Operation | Needs | Leaves behind | How the exploit makes "needs" true |
|---|---|---|---|
| `read(F)` | byte at `F-16` in {0,3} | `F-16`, `F-8` changed | ... |
| `write(X, v)` | byte at `X-8` in {0,3} | `X-8` changed | ... |

- Fill in one row per use in the exploit. The last column must name a value you put there, or one you read first.
  "Measured as 0 once in gdb" is not an entry.
- Never probe: an in-bounds read of an address you have not shown to be valid ends in the engine's own type dispatch
  with a garbage tag. If the script segfaults, look at the crash site first. A jump table or a clone/drop of a value
  means a probe went wrong, not that the primitive is unstable.
- A debugger changes the heap layout (extra environment, different loader path, plugins). Use it to learn structure
  layouts and mechanisms; take every address and offset between objects at run time.
- To make a region writable under such a gate: first pass sets the gate bytes to a known value using writes whose own
  gate you control, second pass writes every qword from the highest address down, zeros included, so each write
  repairs what the one above left behind.

## 2. Find objects by a read-only signature

- Give your spray objects a shape that the out-of-bounds read can recognise without writing: a chosen reference
  count, capacity and length (for example three holders and three elements), unique integer sentinels in the data.
- Check the signature with a small diagnostic script that only prints what the scan sees. Hidden references (a
  registry, a weak pointer) change the counts; one run shows the real numbers.
- Confirm identity once with a reversible test (point object A at object B's buffer, see B's sentinel through A,
  restore) before trusting A as the vehicle.

## 3. Bits and floats without typed arrays

Addresses below 2^52 fit a denormal double exactly, if the engine does not flush denormals:

```js
function bits_of(v)  { return v * Math.pow(2, 537) * Math.pow(2, 537); }    // denormal -> integer
function denorm_of(p){ return p * Math.pow(2,-537) * Math.pow(2,-537); }    // integer  -> denormal
// any 64-bit pattern with exponent field e (1..2046) and 52-bit mantissa m, e.g. 8 ASCII bytes:
var f = (4503599627370496 + m) * Math.pow(2, e - 1075);
```

- An ordinary number run through `bits_of` gives `Infinity`: a cheap "is this a pointer" test.
- Test one round trip through the same store path the exploit uses; an interpreter path and a JIT path can differ.
- Integer-valued doubles have a zero low byte. Use them wherever a gate reads the low byte of your data.

## 4. A libc address from a freed chunk, without breaking the heap

1. Layout: take the chunks one after another from the top chunk (build the source once, then copy it several
   times; growing an array by pushes leaves holes that scatter later allocations). Order: guard, target, guard.
   Check adjacency at run time from the leaked addresses, and skip to the next target if it fails.
2. Target size above the tcache limit (0x410) and below the mmap threshold. Read its size field before the free.
3. Free two or three smaller large chunks first (decoys), then the target. Then make one allocation of a size no
   tcache bin holds. That sorts the target into its large bin; later small requests are cut from the decoys.
4. Read `fd` (and `bk`). Alone in a bin, both point at that bin's head inside `main_arena`. The base follows without
   knowing which bin: `y = ptr - unsorted_head_offset; base = y - (y % 4096)`, accepted only if `y % 4096` is a
   multiple of 16 and small. `unsorted_head_offset` is `main_arena + 0x60` in that libc.
5. If the read changed the size field or `fd`, write them back before the next allocation. A malloc that walks the
   chunk while its size is wrong aborts the process.

Look for an easier source first: a GOT entry or a data pointer that the read reaches as it is.

## 5. House of apple 2 with `system(fp)` (checked on glibc 2.36, x86-64)

`exit()` flushes every `FILE` on `_IO_list_all`. A fake `FILE` there gives a call with `rdi = fp`, so the fake
`FILE` can start with the command and no stack pivot or `setcontext` is needed.

| Offset in fake `FILE` | Value |
|---|---|
| 0x00 | command string starting with two spaces, e.g. `"  /readflag\0"` (as `_flags`: bits 0x2, 0x8, 0x800 clear) |
| 0x18, 0x30 | 0 (read as `_wide_data->_IO_write_base` and `->_IO_buf_base` when `_wide_data = fp`) |
| 0x20, 0x28 | `_IO_write_base` < `_IO_write_ptr` (0 and 1) |
| 0x68 | `_chain` = 0 |
| 0xa0 | `_wide_data` = fp |
| 0xc0 | `_mode` = 0 |
| 0xd8 | `vtable` = `_IO_wfile_jumps` |
| 0xe0 | `_wide_data->_wide_vtable` = fp + 0x80 |
| 0xe8 | (fp + 0x80) + 0x68 = `__doallocate` = `system` |

- Link it with one write: `_IO_2_1_stderr_._chain = fp` (stderr is the list head and is skipped when unused), or
  `_IO_list_all = fp`.
- Path: `exit` -> `_IO_cleanup` -> `_IO_flush_all` -> `_IO_wfile_overflow` -> `_IO_wdoallocbuf` -> `__doallocate(fp)`.
- `system` needs `/bin/sh` in the target and one spare process. If the sandbox has neither, use the same table with a
  gadget chain instead (check which register `setcontext` reads in that libc).
- Confirm the offsets against the target's own libc: `_IO_wfile_jumps`, `system`, `_IO_2_1_stderr_`, and that
  `_IO_wfile_jumps + 0x18` is `_IO_wfile_overflow`.

## 6. Choose the trigger

- Break on `exit`, `_exit` and `abort` for each way the program can end: normal end, uncaught error, panic.
- Prefer an end that calls `exit()` without the program's own teardown. Destructors and collectors walk the heap you
  changed. In one engine an uncaught script error did exactly that.
- A path that ends in `abort` or `_exit` never flushes; FSOP cannot fire there.

## 7. Keep a debug channel

- If output appears only on a clean exit, build in stages that each print and end cleanly. Add the next stage only
  when the previous one prints the same values on three runs.
- Do not test with a busy loop ("hangs if the leak worked"): a hot loop gets compiled and allocates.
- Make a local stand-in for the target's win condition (a `/readflag` that prints a marker) and judge the last stage
  by its effect.
- Run the final script in the launch mode of the remote (its container image) before spending a remote attempt.
  Give the script self-checks that print one line and end normally when a check fails.
