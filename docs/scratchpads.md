# Persistent scratchpads

Marionette keeps one scratchpad of her own and one for each contact. Both survive restarts. For example, she can keep a question about rhyme in her own pad while tracking which draft you want to revise in yours. Switching contacts changes only the contact pad.

| Scope | What belongs here | Access |
|---|---|---|
| `contact` (default) | Unfinished work with the current sender | Marionette can read and edit only that contact’s pad. Linked terminal and Discord accounts share it through the [contact UUID](contacts.md). Matching display names do not link contacts. |
| `personal` | Marionette’s own interests, goals and open questions | The pad follows her [soul UUID](soul.md) and is available in **every conversation**. The application allows edits only during owner turns. |

**Keep private details out of the personal pad.** A guest can ask about its contents. The application checks who can edit it, but the model must judge whether the text is safe to share. Use [contact notes](contact-notes.md) for lasting facts about a sender.

## Reading and editing

Each pad has its own limits. Ask Marionette to put a task in your Focus or review her own Intentions. She decides when to use the tools. Intentions do not schedule actions.

| Section | Character limit | Intended use |
|---|---:|---|
| `focus` | 1,500 | Current task |
| `working_space` | 3,000 | Tentative findings, draft details or open questions |
| `intentions` | 1,500 | Possible next steps |

Both [scratchpad tools](../src/marionette/memory/scratchpads.py) accept an optional `scope`. Neither accepts a contact selector.

- `read_scratchpads` with `{}` reads the contact pad. Use `{"scope":"personal"}` to read Marionette’s own pad.
- `update_scratchpad` replaces one section. For example, `{"pad":"focus","content":"Compare the two outlines."}` updates the contact pad. During an owner turn, `{"scope":"personal","pad":"intentions","content":"Explore internal rhyme."}` updates Marionette’s pad. Empty text clears the selected section.

Successful calls return the selected scope and all three sections with character counts and remaining capacity. Check `success` and `changed` after an edit. Invalid edits leave the previous text intact. A recognized [no-save request](contact-notes.md#reading-and-updating) disables writes to both pads for that turn.

## What survives

The [scratchpad store](../src/marionette/memory/scratchpad_storage.py) saves each changed section immediately in [SQLite](storage.md#what-is-stored), even if the reply later fails or is cancelled. The next ordinary request includes each nonempty pad in sender metadata as `scratchpads` (contact) or `personal_scratchpads` (Marionette), with UTC update times for saved sections. The snapshots count toward the [input budget](context.md) and stay out of retained chat history. Treat them as working notes and check whether older plans still apply.

If a request with scratchpad text cannot fit even after removing all history, Marionette retries with the available scope names. She can still call `read_scratchpads` or clear a section. The saved text stays intact. The usual input limit still applies to the message.

Restart, context rollover, `/clear` and `/resetskills` preserve both pads. [`/resetmemory` and `/resetall`](reset-memory.md) clear Marionette’s pad and every contact pad. Clearing a single section can still leave copies in earlier messages or [diagnostics](log-retention.md).

On upgrade, pads start empty. The earlier RAM-only contents disappear when that process stops, and the application never reconstructs them from transcripts. [Back up and restore](storage.md#backup-and-restore) the database with the matching contact profiles and soul.

## Verification

[Scratchpad tests](../tests/core/memory/test_scratchpads.py) exercise reopening the database, linked accounts, guest isolation, failed edits and large inputs. [Storage tests](../tests/core/persistence/test_storage.py) cover schema migration, backup and SQL export. [Reset tests](../tests/core/memory/test_memory_reset.py) check both stored and in-memory contents.

On January 1, 2027 the installed 9B model ran on CPU with a synthetic profile. It saved distinct contact and personal Focus entries. A fresh chat process and model server using the same test data quoted both correctly without receiving their text in the question. The stored rows matched before and after the restart. This checks one explicit request. It leaves spontaneous use and long-session accuracy unverified.

The [December 31, 2026 scratchpad checks](experiments/skills-2026-12.md#v14-evaluation-on-2026-12-31) covered repeated edits, cancellation and prompt compaction. A model can keep revising its working notes without finishing the task. The owner can use `/cancel` to interrupt a turn.
