# dispatch

Work orders from the dispatcher (the person or Claude session that runs `BOARD.md`) to agents it cannot message directly.

- File name: `dispatch\<agent>\<HHmm>_<category>_<challenge>.md`. Agent names are labels you choose,
  for example `ag-1`, `ag-2`, `gpt`.
- The dispatcher writes one file per order and tells the user the path.
- An agent with file access: the user pastes the path ("Read and follow <path>").
- A chat assistant that cannot read local paths: the user uploads the file or pastes its content.
  Its orders use `_TEMPLATE_gpt.md` and hold no local paths, only the facts it needs.
- Orders are never edited after they are handed out; a change is a new order that names the old one.
- Templates: `_TEMPLATE_agent.md` (agents with file access), `_TEMPLATE_gpt.md` (consult only).
- State claims as "claim / how it was tested / not tested yet" (see "Handing over" in `AGENTS.md`), and check each one
  against `notes.md` before the order goes out.
- Every order carries its own limits (time box, tools, scope). Test an agent's limits before the
  event (see the self-test table in `BOARD.md`) and write what it cannot do into its orders.
