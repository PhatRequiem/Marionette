# Conversation and diagnostic storage

Marionette stores conversations, [scratchpads](scratchpads.md) and shutdown-saved diagnostics in **`data/conversations/marionette.sqlite3`**. Python's standard-library `sqlite3` module provides local storage without a database service, account, or new pip dependency. The application uses [`persistence/storage.py`](../src/marionette/persistence/storage.py). Operators use [`storage.sh`](../scripts/native-linux/storage.sh). Character entries remain Markdown under `data/contact_notes/` with the 1,375-character limit. Identities remain JSON under `data/contacts/`.

## Where to change storage

[`storage.py`](../src/marionette/persistence/storage.py) keeps the operator commands and existing Python imports together. The implementation lives under [`persistence/`](../src/marionette/persistence/).

| Module | Responsibility |
|---|---|
| [database.py](../src/marionette/persistence/database.py) | Open SQLite connections and manage session, message, event and reset transactions. |
| [migrations.py](../src/marionette/persistence/migrations.py) | Check the schema version and apply upgrades on writable opens. |
| [streams.py](../src/marionette/persistence/streams.py) | Route diagnostics to the [RAM recorder](log-retention.md), capture terminal and Discord bytes, and follow live or saved views. |
| [backup.py](../src/marionette/persistence/backup.py) | Verify SQLite backups and export a consistent SQL snapshot. |

Read-only views, backups and [diagnostic queries](log-queries.md) can inspect supported older schemas without applying migrations. The recorder uses the same schema in RAM so live and saved readers can interpret the same event IDs.

## What is stored

Schema version 6 includes these primary tables.

| Table | Contents |
|---|---|
| `sessions` | Launch UUID, UTC start and clean end timestamps. An absent end can mean still running or interrupted. |
| `messages` | Session/correlation/conversation IDs, contact UUID, source and sender ID, UTC receipt timestamp, role, kind, content, and status. Kinds distinguish incoming text, reasoning, final answers, and command notices. |
| `scratchpads` | Latest nonempty `content` for each `(scope, owner_uuid, section)`. The UUID identifies the soul for `personal` or the current contact for `contact`. Each row records the last edit time in UTC (`updated_at`) and the source turn’s `session_id` and `message_id`. Clearing a section deletes its row. |
| `events` | Global event number, session UUID, UTC receipt timestamp, stream, routing category, explicit message correlation ID when present, and original output bytes. |

Messages are recorded independently of the context window. User input is saved before processing; streamed reasoning is collected and saved on completion or interruption, while the terminal stream preserves output already displayed. Only a valid final answer is saved as an answer. A received input is not proof of successful generation or delivery. Discord delivery outcomes remain separate events. Tool requests/results, token usage, sampling, model loading, cache operations, and other technical details remain diagnostic events, not extra conversation messages.

Events preserve the terminal output (including display codes), Discord output (JSON records and connection events), and the diagnostic events retained when the RAM recorder shuts down. Live routine diagnostics are not immediately persisted; see [RAM retention](log-retention.md). Original bytes are BLOBs, including invalid UTF-8, control bytes, and partial final lines. They need no Base64 expansion. Server/model categories select views; shared/unknown/error events are stored once and appear in both. Exact terminal/runtime/Discord evidence still repeats some conversation content. This is not complete deduplication or compression, and no size reduction is promised.

Indexes support session-order reads, explicit message IDs, person/time lookup, and conversation lookup. No full-text search index is enabled yet. Source fields and UUIDs carry provenance; diagnostic IDs are reserved in blocks, so numeric ordering across streams is not receipt order; use timestamps and correlation IDs. Raw runtime lines are not assigned a message ID based on proximity.

## Behavior and lifecycle

Foreground Discord adds a fifth terminal. Three diagnostic windows read the existing recorder’s RAM buffer through a private same-user socket, then fall back to saved rows after exit, using existing formatting/colors. The Discord connection attaches to the database/session identified by the running main chat. Closing a viewer does not stop recording. `script` still supplies the terminal recorder's PTY, but outputs to SQLite through a pipe rather than saving a text file. Main chat continues to display all interfaces while keeping model histories separate.

SQLite uses WAL mode, foreign keys, a 10-second lock timeout, and `synchronous=FULL`. Conversation/terminal/Discord writes use short transactions. Routine diagnostics use RAM; the surviving buffer and error windows are saved in one shutdown transaction. The database is created with mode 600; launchers use a private umask. Keep it on a local filesystem. WAL and SHM sidecars may exist while open; never delete them or copy only the live main file as a backup. Read viewers do not hold a long transaction. Storage failures are reported rather than silently falling back to unrecorded text output. Records not yet received/committed can be lost on forced termination. A failed write or interrupted session is not a successful saved conversation.

The launcher sets `sessions.ended_at` only after the main terminal and diagnostic recorders finish successfully. A session can have an end timestamp even if the model server failed. A missing timestamp can mean recording is active, a recorder failed, or shutdown was interrupted. See [shutdown saving and limits](log-retention.md#shutdown-saving-and-limits) for the risk of losing unsaved diagnostics. Discord may append its final disconnect events afterward. Stop both main chat and Discord before maintenance or a complete final-session export.

Restart begins fresh conversation histories. `/clear` clears only the originating active history and preserves stored records. The application supplies contact notes and nonempty [scratchpads](scratchpads.md) automatically. It never replays saved transcripts into context. The model can request [scoped diagnostics](log-queries.md). [Rolling diagnostic retention](log-retention.md) preserves conversations and scratchpads while expiring older diagnostics.

Schema 2 also adds diagnostic batches, policy/sequence state, retained failures, shared error evidence, and a bounded recent-context ring. The [retention guide](log-retention.md) describes the 20 MB batches, 500 MB diagnostic payload budget, last 20 failures with surrounding events, and shutdown saving. Existing schema-1 databases upgrade through schema 2 to schema 3 transactionally; schema 3 renames the contact UUID column without changing retention.

## View and export

From the checkout, list sessions and substitute the desired UUID below:

```bash
./scripts/native-linux/storage.sh sessions
./scripts/native-linux/storage.sh view SESSION_UUID model | python src/marionette/log_view.py diagnostic
./scripts/native-linux/storage.sh view SESSION_UUID reasoning | python src/marionette/log_view.py reasoning
./scripts/native-linux/storage.sh view SESSION_UUID server | python src/marionette/log_view.py diagnostic
./scripts/native-linux/storage.sh view SESSION_UUID discord | python src/marionette/log_view.py discord
```

Add `--follow` after the view name to follow a running session. `terminal` exports the exact displayed output bytes; those contain active terminal control codes. The diagnostic viewers escape original control bytes for safe reading.

Text exports preserve compatibility with the existing [message snapshot utility](log-snapshots.md). Export related views under the same prefix:

```bash
umask 077
mkdir -p data/conversations/exports
./scripts/native-linux/storage.sh view SESSION_UUID server > data/conversations/exports/SESSION-server.txt
./scripts/native-linux/storage.sh view SESSION_UUID model > data/conversations/exports/SESSION-model.txt
./scripts/native-linux/storage.sh view SESSION_UUID discord > data/conversations/exports/SESSION-discord.txt
```

These optional exports are created manually. The snapshot utility reads them or the database directly, including retained error evidence. It has no model connection. While `exports/` contains files, [live memory resets](reset-memory.md#file-checks-before-deletion) stop for operator review because filenames alone cannot establish ownership.

For a portable complete export including structured messages, schema, indexes, provenance, and exact BLOB bytes:

```bash
umask 077
./scripts/native-linux/storage.sh export > data/conversations/export.sql
```

The SQL dump uses one read transaction for a consistent snapshot. It can be imported into an empty SQLite database with Python's `sqlite3.Connection.executescript`. Treat an SQL dump as executable database instructions: import only trusted exports. UUIDs and timestamps are preserved. JSON identity records and Markdown characters must be backed up separately when preserving a complete personal-data state.

The SQL exporter writes text containing embedded NUL or carriage returns as
UTF-8 hex literals cast back to text. This preserves the suffix after a NUL and
original line endings across text-mode imports. Use an empty UTF-8 SQLite database
for restoration (SQLite's default).

## Backup and restore

Stop main chat and Discord for a complete session boundary. Use a new destination; this command refuses to overwrite an existing file:

```bash
./scripts/native-linux/storage.sh backup data/conversations/backup.sqlite3
```

This uses SQLite's backup API (including committed WAL data, but not unsaved RAM diagnostics) and checks database integrity. The command is also safe for a consistent database snapshot while writers run, although later events are naturally excluded. Move the backup to separate private storage for protection against disk loss.

Restore while both applications are stopped. Move the current database and any matching WAL/SHM files aside together, copy the verified backup to `data/conversations/marionette.sqlite3`, and set permissions to 600. Do not combine sidecars from different database copies.

Both the SQLite backup and SQL export include scratchpads. Back up and restore [contact profiles](contacts.md#backup-and-maintenance) and the [soul](soul.md) separately with the database so their UUIDs match the saved pads. Include [contact notes](contact-notes.md#inspection-backup-and-restoration) for the corresponding profiles. Active histories start empty.

Synthetic tests verify same-version SQLite backup restoration and SQL export/import into a fresh SQLite file, including raw bytes, messages, IDs, and timestamps. **Migration to a different database engine is not implemented or verified.** Unexpected schema versions fail explicitly; there is no silent reset. No old-text import is implemented.

The [November 11, 2026 SQLite check](experiments/diagnostics-2026-11.md#sqlite-recording) verified recording, export inspection and clean shutdown before the RAM recorder was introduced. See [current retention](log-retention.md) for the shutdown and crash limits.

## Fresh personal-data start

Ask the development agent to **reset memory** using the [operator instruction](../AGENTS.md#operator-instruction-reset-memory). This clears local conversations, scratchpads, logs, souls, other profiles, self-description revisions, and project-local copies of those memories. Both permanent UUIDs and Phat's name, linked Discord account, and owner status remain. The self name and sheet start blank. The application stays installed and stopped. Ordinary restart does not perform this wipe.

This is not a model tool or runtime slash command. Discord-hosted messages and backups outside the project are outside its scope. Local deletion is not a secure disk-erasure guarantee. See the operator instruction for the complete preservation and shutdown requirements.

SQLite is [public domain](https://sqlite.org/copyright.html). Design references: [WAL](https://sqlite.org/wal.html) and [Python SQLite interface/backup](https://docs.python.org/3/library/sqlite3.html). Installed versions are recorded in [licenses](licenses.md).

## Contact UUID schema migration

Writable opens upgrade conversation databases to schema 3 transactionally: `messages.person_uuid` becomes `messages.contact_uuid`, with the corresponding index renamed. Existing messages, IDs, and raw diagnostic payloads are preserved. Read-only inspection still accepts schemas 1 and 2. Retention behavior and RAM budgets are unchanged. Synthetic tests verify the column migration and reopen; this is SQLite schema migration, not cross-database migration.

Schema 4 adds one private `memory_epoch` metadata row for coordinated live resets. It migrates transactionally from schema 3 without rewriting existing messages. See [live reset](reset-memory.md) for deletion boundaries and retained active session metadata.

## Searchable diagnostic metadata (schema 5)

Writable opens migrate schemas 1–4 transactionally through schema 5, including the
recorder's in-memory SQLite store. Original payload bytes and IDs are preserved.
Migration scans existing events and protected evidence once to backfill recognized
metadata; large retained databases can therefore take longer to open the first time.
Read-only tools accept older versions without upgrading them. Do not run an older
writer against a schema-5 database.

Both `events` and `error_evidence` have nullable text columns:

| Column | Meaning |
|---|---|
| `event_type` | Recognized envelope type, e.g. `model_usage`, `tool_identity`, `processing_end`, `discord_chunk_sent`, `discord_delivery_end` |
| `request_number`, `tool_number` | Original per-message ordinals, e.g. `01`; use session + message ID to scope them |
| `tool_name`, `protocol_tool_call_id` | Name and original protocol ID from the explicit tool-identity record |
| `contact_uuid`, `display_name`, `preferred_name` | Identity as recorded in the sender-identity event; names are labels, not unique keys |
| `conversation_id` | Explicit conversation-selection marker or Discord sender envelope |
| `sender_id`, `channel_id`, `outgoing_message_id` | Explicit identity/delivery envelope values where present |

`log_metadata.py` defines the recognized types. Unknown/raw runtime events retain
null metadata, rather than gaining guessed message ownership. Conversation prose
and JSON transcript content are never scanned for embedded metadata. Truncated
protected evidence is left unclassified. Metadata is not copied from neighboring
records, so most diagnostic events obtain conversation/contact scope through a join
on `(session_id, message_id)` to `messages`, not their own `conversation_id` column.

Indexes cover session/type/time, session/message/request/tool, session/tool name,
message correlation and sender/time, alongside the existing contact/time indexes.
For example, read recorded model usage for one session:

```sql
SELECT id, message_id, recorded_at, raw
FROM events
WHERE session_id = :session AND event_type = 'model_usage'
ORDER BY recorded_at, id;
```

Protected evidence can be searched with the same metadata fields, using
`event_id` instead of `id`. Deduplicate by event ID when combining both sources.
A missing record can mean expired evidence, not proof that the event never happened.
Names remain in the contact registry and searchable retained sender-identity diagnostics;
resolve names to permanent contact UUIDs and handle ambiguity before searching.
Historical names are not guaranteed after diagnostic expiry. No full-text index
or unrestricted log search is provided. The snapshot reader remains operator-only. The [query handler](log-queries.md) accepts bounded request forms from
operators and the explicitly registered Qwen-Agent `query_logs` tool.

Synthetic checks verify schema-4 backfill, indexed lookup, raw-byte/ID preservation,
protected evidence after rolling eviction, shutdown saving, and reset deletion.
The storage suite separately checks same-version backup restore and SQL export/import;
these are SQLite tests, not cross-engine migration verification.

## Persistent scratchpads (schema 6)

Opening a schema 5 database for writing adds an empty `scratchpads` table in the migration transaction. Earlier databases upgrade through the preceding steps. No messages or diagnostic events are imported into scratchpads. Read-only inspection accepts schemas 1–6. Use a separate compatible database when returning to an older checkout.
