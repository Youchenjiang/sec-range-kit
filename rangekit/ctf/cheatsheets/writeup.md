# Team write-up

For the one document a team hands to the organisers. Keep two things apart from the start:

| | For the organisers | For yourselves |
|---|---|---|
| Content | short: idea, steps, key code, flag, who solved it | everything: dead ends, logs, whole scripts |
| Length | about 1 to 2 A4 pages per challenge | no limit |
| Form | one PDF | the challenge folders and `Writeups\` |

Pasting whole scripts into the PDF makes a document of hundreds of pages that nobody reads.

## Build it

Copy `rangekit/ctf/templates/writeup/` to a folder of its own, list the challenges in `writeup.json`, write one short
Markdown file per challenge, then run in Kali:

```bash
python3 -I rangekit/ctf/helpers/writeup_pdf.py <folder>/writeup.json --pdf
```

The first page is an overview that links to every challenge, and each challenge links back. The build stops on
unfinished text (待補, TODO), a missing image or a PDF over `max_mb`.

| Key in `writeup.json` | Meaning |
|---|---|
| `scoreboard`, `scoreboard_caption` | optional screenshot on the first page; caption is `width\|text` |
| `sections` | tables of the overview; use a second one for King of the Hill (`result` instead of `points`) |
| `point` | the idea in one short phrase |
| `zoom` | 0.5 to 1; use about 0.9 when a challenge runs a few lines over a page |
| `notes` | lines under the tables |

## What to draw

| Challenge | Section |
|---|---|
| Several bugs or states in a row (pwn, web, lateral movement) | `### 攻擊鏈` with a ```` ```chain ```` block |
| A calculation or a recovery in stages (crypto, reverse) | the same block under `### 解題流程` |
| One step | no drawing |
| Puzzle, photo, game, visual output | a screenshot: `![60\|caption](img/x.png)` |

- One box is one change of state: what you had, what you did, what you have now. Four to eight boxes, a short phrase each.
- A caption says what to look at. Say so when a picture was made after the contest from saved files.

## Before you send it

- [ ] Read what the form asks for: language, size limit, who solved what. Follow that over this sheet.
- [ ] Every flag was copied by a script from the accepted one, not retyped.
- [ ] Every excerpt marks its cuts (`# ...（省略：...）`); none is presented as complete.
- [ ] Solver names were confirmed by the people, not taken from the submitting account.
- [ ] No local paths, session names, tokens or notes to yourselves.
- [ ] Someone who did not solve the challenge understands the page.
- [ ] Look at every page of the PDF: no script cut in two, no half-empty page, links work.
- [ ] After sending, keep the exact file and its SHA-256; do not rebuild over it.
- [ ] Check when publishing is allowed.
