# Temporary scratchpads

Marionette keeps one scratchpad in RAM per [contact UUID](contacts.md). When a sender changes, the application selects that contact’s pad before counting tokens and calling the model. Linked terminal and Discord accounts share the same pad even though their chat histories are separate. Matching display names do not link contacts.

| Section | Character limit | Intended use |
|---|---:|---|
| `focus` | 1,500 | Current task |
| `working_space` | 3,000 | Tentative findings, draft details or open questions |
| `intentions` | 1,500 | Possible next steps |

Ask her to put a task in Focus or review her working notes. She decides when to use the tools. Intentions do not schedule actions.

- `read_scratchpads` takes `{}` and returns the three sections with counts and remaining capacity.
- `update_scratchpad` replaces one section, for example `{"pad":"focus","content":"Compare the two outlines."}`. Empty text clears that section. Invalid edits leave the previous text intact. Neither tool accepts a contact selector.

The current snapshot appears in sender metadata only when a section has content. It counts toward the input budget. The app omits this snapshot from retained chat history so old copies do not accumulate. A successful edit takes effect immediately, even if the final reply fails. The next turn receives the latest snapshot.

Scratchpads survive sender switches, context rollover and `/clear`. Restarting chat or running `/resetmemory` or `/resetall` empties all pads. The [owner-only reset commands](reset-memory.md) also include `/resetskills`, which leaves the pads in place. There is no scratchpad file or automatic restoration. Text mentioned in chat, replies or diagnostics can remain in [saved records](log-retention.md). Use [contact notes](contact-notes.md) for facts that should persist across launches.

The [December 31, 2026 scratchpad checks](experiments/skills-2026-12.md#v14-evaluation-on-2026-12-31) covered repeated edits, cancellation and prompt compaction. A model can keep revising its working notes without finishing the task. The owner can use `/cancel` to interrupt a turn.
