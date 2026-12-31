# Post-Contest Cleanup & Routing SOP

> A repeatable procedure for winding down after a contest or range exercise:
> what to preserve, **where each artifact goes** (`sec-events` / `sec-range-kit` /
> `sec-compendium`), what to reclaim, and the checks that gate each step.
>
> This exists so cleanup is *imitated*, not re-derived every time. The data shape
> changes per contest; the procedure below does not.

## 0. The three repos (and the two non-repo sinks)

| Destination | Visibility | Holds | One-line test |
|---|---|---|---|
| **`sec-events`** | private | The event's own record | *"What happened this once."* |
| **`sec-range-kit`** | public | Battle-tested tooling you clone and run on the next game day | *"What I'll re-run."* |
| **`sec-compendium`** | public | Teaching material (courses, study groups, playbooks, exams) | *"What I'll teach."* |
| **Local evidence store** (`SECURITY_LAB_DATA_ROOT`) | local only | Raw images, memory dumps, carved artifacts | *"Heavy bytes a repo must not carry."* |
| **GitHub Release asset** | per-repo | A zipped full-archive snapshot + SHA-256 | *"Durable backup of the heavy originals."* |

`sec-range-kit` and `sec-compendium` are **sister projects**: kit = 🛠️ tooling,
compendium = 📚 teaching. Both are **public** — nothing secret, no raw evidence.

## 1. Routing: where each artifact goes

**An event is never a dead end.** Every contest yields two things, and they are
routed **separately**:

- an **instance** — the record of what happened this once, and
- one or more **lessons** — the transferable technique, method, mistake→fix, or
  reusable script inside it.

The instance is archived. **The lesson is the payoff — it is always extracted and
taught.** Do not let a write-up stop at `sec-events`: the experience inside it is
exactly what feeds the kit and the compendium. Teaching from contest experience is
the point of running contests, not a side effect.

### Route the INSTANCE (the record)

The instance **belongs to the event**. The question is almost never *whether* it
reaches `sec-events` but *how* — git tree, Release/LFS, or (for live secrets only)
not at all. Only a live secret is barred from the repo outright.

```
Live SECRET? (VPN .conf · .pem/.key · API token · password · session cookie)
     → NEVER in any git repo — history is permanent; rotation is the only fix, and a
       private repo can later be shared, cloned, or made public. Local only.
       If one was ever committed, rotate it.
       ** Classify by FORMAT + EXPIRY, not by keyword. ** "live" is the operative word:
       an EXPIRED token, a torn-down instance's SECRET_KEY, or a salted password HASH
       (bcrypt/argon2/bcrypt-sha256) is not a live secret. Don't let the string "token"
       or "secret" in challenge answer text trip a keyword filter (false positive); and
       don't wave through a plaintext API token just because it sits next to hashes.
       Verify: is the value plaintext or a hash? has the token's expiry passed? is the
       instance it authenticates still up?  See scripts/win-safe-rmtree.ps1 note below.

Raw EVIDENCE / heavy originals? (.E01 · memory dump · carved artifacts · full archive)
     → sec-events, but NOT git-tracked (size). Attach as a Release asset (zip + SHA-256)
       or via Git LFS; keep working copies in the local evidence store with provenance
       in INVENTORY. (This is the EOF full-archive pattern.)

PII? (real emails · rosters · a DB dump with personal data)  — and NO live secret
     → never in a PUBLIC repo. Prefer a **private-repo Release asset over a git commit**:
       a Release asset is deletable and never enters permanent git history, which is
       exactly what you want for PII you may later need to purge. Use sec-events (private)
       when it is the team's own event data. Label the Release "private-repo only, do not
       publish". A raw DB dump (e.g. a CTFd SQL dump) is fine here ONCE the secret-scan
       confirms no live secret — expired tokens + salted hashes do not bar it. If a LIVE
       secret is actually present, it stays local until stripped. Others' PII: minimize.

Everything else — authored analysis, writeups, answers, notes
     → sec-events git tree   events/<date>_<name>/   (or dfir-labs/ for lab analysis)
```

So "does it go into the event?" → **almost always yes.** Pick the mechanism:
git-tracked (authored text), Release/LFS (heavy evidence), or not at all (live secrets).

### Route each LESSON — do this for EVERY challenge, solved or not

```
Is it a reusable TOOL or METHOD I (or an agent) will re-apply next time —
a script, validator, parser, checklist, cheatsheet, technique reference?
        │ yes → sec-range-kit   rangekit/<area>/ · docs/ · skills/
        │ no
        ▼
Is it material to TEACH PEOPLE — a course, study-group module, exam, playbook?
        │ yes → sec-compendium
```

**Both repos teach**, at different audiences:

- **`sec-range-kit`** teaches *you and your agents* — a method to re-run next time
  (technique references, cheatsheets, skills). Most distilled solve-lessons land here.
- **`sec-compendium`** teaches *people* — courses, study groups, exams, playbooks.

A single solve usually produces **all three outputs at once**: the record →
`sec-events`, the technique/script → `sec-range-kit`, the course/exam →
`sec-compendium`. Strip event-specific identifiers (hostnames, flags, team names,
embargo-bound details) from anything promoted to the public kit or compendium; the
event keeps the raw, the public repos keep the reusable distillate.

### Worked examples

One solve commonly appears on **several rows** — archive the instance, teach the lesson:

| Artifact | Goes to | Why |
|---|---|---|
| **One solved challenge** → its raw write-up | `sec-events` | Instance / record |
| **…same solve** → the technique distilled as a cheatsheet/skill | `sec-range-kit` | Lesson for you/an agent |
| **…same solve** → a study module or exam built from it | `sec-compendium` | Lesson for people |
| Solved write-up of a specific challenge | `sec-events` | Event record |
| `03-questions.md` answer table for a scenario | `sec-events` | Event record |
| Per-event retrospective / BOARD.md | `sec-events` | Event record |
| A new E01 triage script you wrote mid-contest | `sec-range-kit` `rangekit/dfir/` | You'll re-run it |
| A CTF laptop-prep checklist | `sec-range-kit` `rangekit/ctf/` | You'll re-run it |
| A reverse-engineering cheatsheet distilled from a solve | `sec-range-kit` `docs/` | Reusable method |
| "How to approach AD DFIR" lesson | `sec-compendium` | Teaching |
| An exam/study module built from a challenge | `sec-compendium` | Teaching |
| VPN `.conf`, `.pem`/`.key`, **live** API token, plaintext password | NEVER in any repo (local only) | Live secret — git history is permanent |
| `.E01` / memory image / carved artifacts / full archive | `sec-events` as a Release asset or LFS (+ local working copy) | Heavy evidence — in the event, not git-tracked |
| CTFd/DB dump — PII + **expired** token + salted hashes, no live secret | PRIVATE `sec-events` **Release asset** (not a git commit) | No live secret; Release is deletable & stays out of git history |
| CTFd/DB dump that really does hold a **live** secret | Local only, until the live secret is stripped | A live credential bars it; expiry/hash do not |
| Team's own roster / PII, no secrets | PRIVATE `sec-events` (git ok, or Release if you may need to purge it) | Private, team's own, already shared |

## 2. The procedure (run in order)

> **Golden rule: preserve before you delete.** Push and *verify on origin*
> before reclaiming any local space. Never delete-then-save.

### Step 0 — Triage completeness (don't trust first-pass counts)

Before "organizing", confirm the analysis is actually done. For each challenge/case,
classify as **done / live-gated (unfinishable) / genuinely unfinished** using the
source-of-truth file and the platform solved-state — not a surface file count.

- Verify "solved" by evidence or hash, not by a writeup's claim.
- A platform window that has closed caps what is gradeable; that is *done*, not a gap.
- Only genuinely-unfinished items get more work before cleanup.

### Step 1 — Preserve the authored layer → `sec-events`

Collect the **authored** material (writeups, analysis, answer tables, notes) and
commit it to `sec-events` (`events/<date>_<name>/` or `dfir-labs/`).

- **Secret-scan first — classify, don't keyword-match.** Exclude VPN configs,
  `.pem`/`.key`, and any **live** credential. Read the value, not just the field name:
  a token's expiry may have passed, a password may be a salted hash, a "secret"/"token"
  hit may be challenge answer text. A PII dump with **no live secret** is not barred from
  a *private* repo — see §1 (prefer a deletable Release asset over a git commit for PII).
  When you must vet a value, classify its format/expiry **without printing the value**.
- Exclude third-party code, raw evidence, carved trees, and platform API snapshots.
- Use the repo's conventional-commit format and push.

### Step 2 — Full-archive the heavy originals → GitHub Release (optional)

If the heavy originals are worth a durable remote backup, zip the full snapshot,
record its **SHA-256**, and attach it as a **Release asset** (not a tracked file).
Do this when originals may not be re-downloadable later.

### Step 3 — Reclaim local space

Delete only after Steps 1–2 are **verified on origin**. For a Release asset, "verified"
means **download it back and re-check its SHA-256** — a size match is not enough; then
re-hash the local copy and only delete it when the two hashes agree.

- **Junk** (incomplete `.part` downloads, scratch extracts) → delete.
- **Public re-downloadable bulk** (corpus images with source + hash in INVENTORY)
  → delete; they can be re-fetched.
- **Keep** the maybe-irreplaceable raw (past-event images with no re-download path)
  as re-validation insurance, and tool/evidence snapshots the INVENTORY marks as kept.
- Report the deletion manifest (paths + sizes) and confirm before executing.
- **Windows long-path trap:** `Get-ChildItem -Recurse` (and a plain `Remove-Item
  -Recurse`) silently skip paths over 260 chars — the delete leaves deep sub-trees
  behind *and* a follow-up recursive count under-reports them, so you get a false "all
  clear". Forensic trees (browser caches, Unity PackageCache, nested corpora) hit this
  constantly. Use `scripts/win-safe-rmtree.ps1` (dry-run by default; `-Execute` to
  delete): it walks the tree over the `\\?\` prefix, flags the naive-vs-safe count
  mismatch, and deletes nothing when a folder cannot be listed.
- **Junction trap:** a mirror-empty `robocopy /MIR` or a recursive delete can go through
  a junction and remove files outside the tree. The script removes the link only.

### Step 4 — Extract & teach the lessons (the payoff)

This is why the event mattered — do it for **every** challenge, solved or not:

- For each challenge, write down the lesson: the technique, the mistake→fix, the
  reusable script. An unsolved challenge still teaches (what blocked you, what to try).
- Route each lesson per §1: method/technique/skill → `sec-range-kit`; course/exam/
  study module → `sec-compendium`. De-identify before promoting to the public repos.
- Then record provenance: update `INVENTORY.md` (source + SHA-256 so reclaimed bulk is
  re-fetchable) and any per-event index; note what was kept vs reclaimed vs local-only.

## 3. The judgment checklist (the non-automatable part)

These are inspection questions, run per artifact / per large file. They cannot be
fully automated, but they are a **fixed checklist**, not improvisation:

- [ ] **Finished?** done / live-gated / genuinely unfinished (Step 0).
- [ ] **Live secret?** (classify by format/expiry, not keyword) → no repo; local only.
- [ ] **PII, but no live secret?** → private repo only; prefer a deletable Release asset.
- [ ] **Re-downloadable?** public corpus with recorded source+hash → safe to reclaim.
- [ ] **What's the lesson?** Every challenge yields one — extract it; route the method
      to `sec-range-kit`, the course/exam to `sec-compendium`. This is mandatory, not
      "if reusable". De-identify before promoting to the public repos.
- [ ] **Preserved and verified on origin?** → gate before any deletion.

## 4. Guardrails (hard rules)

- **Sessions are deleted, not archived** — save every result *outside* the working
  session before it closes.
- **`sec-range-kit` and `sec-compendium` are public** — never commit VM passwords,
  tokens, API keys, competition secrets, PII, or raw evidence. Respect any
  write-up embargo date before publishing.
- **`sec-events` is private** — the event-record home. **Live** secrets never go in (even
  here — history is permanent); classify by format/expiry (an expired token or a salted
  hash is not a live secret). The team's own PII with no live secret is acceptable here —
  prefer a **Release asset over a git commit** for PII you may later need to purge (the
  asset is deletable; history is not). Heavy raw evidence attaches as a **Release asset /
  LFS**, not as a git-tracked file.
- **Preserve → verify on origin → only then reclaim.**
- Reference heavy evidence from kit docs via a `[LabData] <path>` convention
  relative to `SECURITY_LAB_DATA_ROOT`; never hardcode machine-specific absolute paths.
- Record provenance (source + SHA-256) in the evidence store's `INVENTORY.md` so
  reclaimed-but-re-downloadable bulk can always be re-fetched.
