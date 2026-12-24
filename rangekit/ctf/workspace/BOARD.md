# BOARD

Single writer: the dispatcher (name it here: ______). Workers never edit this file; they keep their own
`<category>\<challenge>\notes.md` current and the dispatcher copies the status here.
The user submits every flag and reports ACCEPTED / REJECTED back to the dispatcher.

Status: `open` -> `working` -> `stuck` / `parked` -> `found` (flag in notes, not submitted) -> `accepted` / `rejected`
Agents: label each one (for example `claude-1`, `ag-1`, `gpt`); a consult-only agent never owns a challenge.

| Category | Challenge | Pts | Owner | Status | Started | Last update | Note |
|---|---|---|---|---|---|---|---|
| | | | | open | | | |

## Shared resources

One owner or a limit for each. Ask the owner before using one.

| Resource | Owner or limit |
|---|---|
| Platform instance quota | |
| Limited remote attempts (challenge, left, who decides) | |
| IDA | |
| Burp | |
| Heavy Kali jobs | one at a time, announced in `notes.md` |

## Announcements

One line for each announcement, hint or rule change. "So we change" must not stay empty; write "nothing, because ..." if so.

| Time | What it says | So we change | Who | Done |
|---|---|---|---|---|
| | | | | |

## Agent limits (fill in before the event)

Test each agent once on harmless input and record what it cannot do. Write the result into its work orders.

| Agent | Can it SSH? | Can it send requests with credentials? | Will it write offensive scripts? | Other limits |
|---|---|---|---|---|
| | | | | |

## Escalation log

One line per escalation: time, challenge, step (hint / second model / consult / parked), by whom.
Take the time from `Get-Date -Format HH:mm`, not from memory.

-
