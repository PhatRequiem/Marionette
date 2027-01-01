# Reset memory from chat

| Owner command | Cleared | Preserved |
|---|---|---|
| `/resetmemory` | Personal memory, chats, scratchpads and logs | All skills and revisions, including any private details in them |
| `/resetskills` | Private learned skills, overrides and revisions | All memory, including active chats, scratchpads and logs that may mention those skills |
| `/resetall` | Both sets of local state | Original skills, permanent IDs, owner mapping and configuration |

All three commands take effect without confirmation. The [foundational skills](skills.md) always remain. Skill-only reset waits for the current turn, checks for database overlap, links, mounts and unrecognized files, then removes only validated private skill files and their directories. See [skill storage](skills.md) for conflicts. It does not advance the memory generation. Combined reset checks both locations before beginning and uses the same recorder boundary as memory reset. External copies remain outside these commands.

Send the chosen command in the main terminal or a one-to-one Discord DM. Only the saved owner contact may run it. Discord authorization resolves the sending account against the saved owner mapping; typing an owner name in a message does not grant access. The local terminal profile selector remains identification, not a secure login.

This is an application command, processed before model inference. It does not depend on the model agreeing to erase memory. `/clear` still clears only the originating conversation history and preserves saved memory and logs. There is no confirmation prompt for `/resetmemory`. Non-owners receive: “Access Denied”

## What /resetmemory and /resetall clear

- All terminal and Discord model histories, all [contact scratchpads](scratchpads.md), pending preparation, soul name and personal description, and previous soul revisions.
- All contact notes and all contacts except Phat. Phat retains the same contact UUID, name, linked Discord accounts and owner status. The live reset clears the preferred name and timezone and refreshes timestamps. It copies the owner record, so extra fields outside the documented schema can survive.
- Saved conversation messages, old sessions, logs, protected error windows, and the recorder's RAM buffer.
- Local memory backups, exports and revisions in the documented memory directories. The [live reset](../src/marionette/memory/memory_reset.py) removes all entries except the active identity files and database with its sidecars in `contacts/`, `contact_notes/`, `soul/`, `conversations/` and the legacy `identities/`, `characters/` and `self/` directories under the active data directory. Keep unrelated files out of these directories. No new backup is made.

The soul UUID is preserved. Configuration, credentials, model weights, installed environments, and documentation are preserved. Discord-hosted messages and external backups are not deleted. Existing terminal scrollback is not erased. This is a logical reset, not secure erasure of SQLite free pages, WAL bytes, or GPU/RAM allocations.

## Live memory reset behavior and safety

Input queued at the terminal before a memory or combined reset is discarded. Wait for confirmation before sending new input. If a Discord reset removes the selected terminal contact, the terminal becomes unassigned. Press Enter and explicitly choose a profile to resume. Discord can still process requests while the terminal awaits Enter. A selected owner remains selected.

The main turn lock waits for pending preparation and serializes the reset with generation. New messages from the old reset generation are discarded rather than replayed into fresh memory. Discord remains connected and the model process remains loaded. The adapter rechecks the generation before sending each reply chunk and notice. An in-flight send cannot be recalled. The running Discord adapter retains the highest message ID it has accepted per channel. It ignores older or duplicate IDs while that adapter remains alive. A restart loses those in-memory watermarks. The application prepares an empty conversation prefix; no old messages are submitted to the next generation.

The live database and its WAL/SHM files stay open. A transaction deletes old payloads and advances a private reset generation. The current session ID and monotonically allocated event IDs remain valid so launchers and live viewers continue working; its start timestamp is refreshed. Reset completion and subsequent activity create new log records, so the running database is not expected to stay empty.

Ordered markers in the diagnostic and terminal streams drain buffered old bytes and acknowledge the boundary. Stale terminal/Discord writers cannot save payloads until crossing the new boundary. The diagnostic recorder discards its old RAM and protected errors; even an interrupted reset cannot save the old generation at shutdown. Discord synchronizes its stream on reset completion or the next fresh message. The ordinary 500 MB / 20 MB RAM retention and latest-20 error-window policy is unchanged.

The command refuses symlinked memory paths and logs outside the active data directory. Such alternate configurations require an operator reset. A failure after reset begins blocks further turns instead of claiming success; inspect the error and restart before continuing. Neither IDs nor current identity files are deliberately deleted before their blank replacements are written atomically. A reset is not an atomic transaction across all JSON/Markdown files and SQLite; a filesystem failure can leave a partial reset.

## Verification

Synthetic checks cover owner commands from terminal and Discord, non-owner rejection, arbitrary stream-marker chunk boundaries, stale disk writers, old RAM suppression on interrupted reset, ID/account preservation, blank soul, local-copy deletion, and normal shutdown after reset. A launcher test runs a conversation, resets, continues chatting using the same server process, and verifies that old conversation text does not return after recorder shutdown. Existing RAM tests still verify no routine diagnostic payload writes and orderly shutdown saving.

These tests establish application behavior, not answer quality or long-session reliability. Mocked Discord tests do not establish live Discord delivery. No private conversation is used as test data.

The [November 11, 2026 GPU check](experiments/diagnostics-2026-11.md#live-memory-reset) covered generation before and after `/resetmemory` with one model load. It predates the separate skills and combined resets.
