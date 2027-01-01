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

- All terminal and Discord model histories, pending preparation, soul name and personal description, and previous soul revisions.
- Marionette’s own [scratchpad](scratchpads.md) and every contact pad, including saved sections in SQLite.
- All contact notes and all contacts except Phat. The [fresh registry](../src/marionette/memory/contacts.py) preserves the owner UUID, name `Phat`, owner status and Discord service/account ID pairs. It sets fresh timestamps, clears preferred name and timezone, and discards other fields on both the profile and account links.
- Saved conversation messages, old sessions, logs, protected error windows, and the recorder's RAM buffer.
- Recognized local memory backups and exports in the active data directory. No new memory backup is made.

The soul UUID is preserved. Configuration, credentials, model weights, installed environments, and documentation are preserved. Discord-hosted messages and external backups are not deleted. Existing terminal scrollback is not erased. This is a logical reset, not secure erasure of SQLite free pages, WAL bytes, or GPU/RAM allocations.

## File checks before deletion

The [file planner](../src/marionette/memory/reset_files.py) checks the entire memory scope before the reset starts. Combined resets also validate the [private skills tree](skills.md#resets-and-verification) before changing memory. Only planned entries can be removed. Keep other files, including personal vaults, outside these directories.

| Under the active data directory | Expected entries |
|---|---|
| `contacts/` | Active `profiles.json` and an optional matching `profiles.v1.backup.json` |
| `contact_notes/` | Valid contact notes named by canonical UUID with the `.md` extension |
| `soul/` | Active `profile.json` and an optional valid `export.json` with the same UUID |
| `conversations/` | Active `marionette.sqlite3` and its WAL/SHM sidecars, recognized schema 5 or 6 copies of `backup.sqlite3` and `export.sql`, and empty `archive/` or `exports/` directories |
| `session/` | Live `log-session.json` and the chat socket when present |

Unexpected entries, links, mounted folders or files, ambiguous archives, legacy identity directories or an alternate database location block the command. The application checks Linux `/proc/self/mountinfo` for bind mounts, including those on the same disk. It refuses the reset if it cannot read the mount table.

For a conflict inside a memory folder, the refusal identifies the folder and omits private filenames. Inspect the affected directories with chat stopped. Move unrelated items to safe storage. Review unrecognized memory copies separately before retrying. Moving a copy elsewhere preserves its contents. Do not edit the directories while a reset is in progress.

## Live memory reset behavior and safety

Input queued at the terminal before a memory or combined reset is discarded. Wait for confirmation before sending new input. If a Discord reset removes the selected terminal contact, the terminal becomes unassigned. Press Enter and explicitly choose a profile to resume. Discord can still process requests while the terminal awaits Enter. A selected owner remains selected.

The main turn lock waits for pending preparation and serializes the reset with generation. New messages from the old reset generation are discarded rather than replayed into fresh memory. Discord remains connected and the model process remains loaded. The adapter rechecks the generation before sending each reply chunk and notice. An in-flight send cannot be recalled. The running Discord adapter retains the highest message ID it has accepted per channel. It ignores older or duplicate IDs while that adapter remains alive. A restart loses those in-memory watermarks. The application prepares an empty conversation prefix; no old messages are submitted to the next generation.

The live database and its WAL/SHM files stay open. A transaction deletes old payloads and advances a private reset generation. The current session ID and monotonically allocated event IDs remain valid so launchers and live viewers continue working; its start timestamp is refreshed. Reset completion and subsequent activity create new log records, so the running database is not expected to stay empty.

Ordered markers in the diagnostic and terminal streams drain buffered old bytes and acknowledge the boundary. Stale terminal/Discord writers cannot save payloads until crossing the new boundary. The diagnostic recorder discards its old RAM and protected errors; even an interrupted reset cannot save the old generation at shutdown. Discord synchronizes its stream on reset completion or the next fresh message. The ordinary 500 MB / 20 MB RAM retention and latest-20 error-window policy is unchanged.

## Interrupted reset recovery

SQLite and the individual files cannot share one transaction. The [live reset](../src/marionette/memory/memory_reset.py) first saves a private `.memory-reset.json` receipt under the active data root. It records the scope, session, generations and fingerprints needed to recheck the plan. It contains no copies of conversations, profiles, notes or skill text. The SQLite transaction commits the new generation before any identity replacement or file removal. Live success requires the file work, both recorder acknowledgements and fresh context preparation.

If chat reports an interrupted reset, let it shut down. Restart with the same [private paths](setup.md#private-paths) through `./scripts/native-linux/chat.sh`. Under the chat and Discord locks, [recovery](../src/marionette/memory/reset_recovery.py) checks the receipt and database before opening a new session or selecting a profile.

- **Before the SQLite commit**, personal files are unchanged. The launcher reports that previous memory was retained. Request a new reset if still wanted.
- **After the commit**, the launcher finishes the authorized scope. It rechecks permanent identities and remaining targets, including any partially removed private skills for a combined reset. A successful recovery clears the receipt. New recorders use the committed generation.
- **If validation or recovery fails**, startup stops. Keep the receipt, inspect the reported conflict privately and resolve it before relaunching. Check for another connection, changed paths or files, storage errors and insufficient space. Do not delete the receipt to bypass recovery. Missing or damaged identity files need operator review.

Standalone `/resetskills` does not use the memory transaction or this recovery mechanism. Stopped [operator maintenance](../AGENTS.md#operator-instruction-reset-memory) remains a separate procedure.

## Verification

Synthetic checks cover [owner and guest behavior](../tests/core/memory/test_memory_reset.py), removal of extra owner and account fields, [file recognition and refusal](../tests/core/memory/test_reset_files.py), [transaction and file interruptions](../tests/core/memory/test_reset_interruption.py) and [launcher recovery](../tests/core/integration/test_reset_recovery.py). They also exercise stale writers, reset markers split across reads, same-server continuation and shutdown saving without the old generation.

These tests establish application behavior, not answer quality or long-session reliability. Mocked Discord tests do not establish live Discord delivery. No private conversation is used as test data.

The [November 11, 2026 GPU check](experiments/diagnostics-2026-11.md#live-memory-reset) covered generation before and after `/resetmemory` with one model load. A January 1, 2027 terminal check used the local 9B model and disposable profiles. An unrelated file blocked `/resetall` before deletion. After the file was moved, `/resetmemory` retained private skills and their revisions, then `/resetall` cleared them. Both resets preserved permanent IDs and the owner link. Generation continued and SQLite integrity and foreign key checks passed after shutdown.
