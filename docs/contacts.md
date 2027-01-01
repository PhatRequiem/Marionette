# Profiles and sender identity

[Terminal input](../src/marionette/interfaces/terminal_input.py) handles the profile menu and keyboard input. [Rendering](../src/marionette/interfaces/terminal_render.py) displays the selected profile and prompt. `memory/contacts.py` stores and resolves profiles without reading terminal input. At main-chat startup, choose a saved terminal profile or **Add new terminal profile**. The initial profile is **Phat**. New names must be unique (ignoring case), printable, and 1–80 characters. A profile receives one random UUID when created; selecting it again never generates a new ID. Restart main chat to select a different terminal profile.

## Saved mapping

`data/contacts/profiles.json` is the authoritative private registry, saved as readable UTF-8 JSON with file permission `600` and atomic replacement. It contains:

- `schema_version`: registry format version, currently 2 (shared by all records).
- `owner_uuid`: the initial Phat profile's permanent UUID.
- `profiles`: records with permanent `uuid`, display `name`, nullable `preferred_name`, nullable IANA `timezone` (such as `America/New_York`), `created_at`, `updated_at`, `linked_accounts` and the optional `terminal_enabled` flag.
- `linked_accounts`: a list of `{ "service": "discord", "account_id": "123" }` mappings. IDs remain strings. Each service/account pair must belong to only one contact. Other service labels can be stored, but only terminal and Discord inputs are currently supported. Terminal identity remains the contact UUID rather than a duplicate account entry.

New profiles receive UTC ISO timestamps with an offset for `created_at` and `updated_at`. Creation time means record creation, not first meeting. Saves through `ContactProfiles.save()` update `updated_at` only for changed profiles; ordinary startup and messages do not touch it. New preferred names and timezones are null until supplied; preferred name falls back to display name when sent to the model. The terminal selector continues to show the display name.

Example (synthetic IDs):

```json
{
  "schema_version": 2,
  "owner_uuid": "3f4186c2-7b9a-4b62-8a47-1d9e0c5f6a32",
  "profiles": [{
    "uuid": "3f4186c2-7b9a-4b62-8a47-1d9e0c5f6a32",
    "name": "Example",
    "preferred_name": null,
    "timezone": null,
    "created_at": null,
    "updated_at": "2026-11-10T12:00:00+00:00",
    "linked_accounts": [{"service": "discord", "account_id": "123"}]
  }]
}
```

These fields are identity metadata, not contact notes. Separate [Markdown contact notes](contact-notes.md) use the same UUID; the model can update those notes but cannot edit this registry.

At startup, the configured `DISCORD_ALLOWED_USER_ID` from `data/discord/.env` is linked to the owner profile if not linked already. No bot token is copied into profiles. With no Discord configuration, terminal profiles still work offline. After adding Discord configuration, restart main chat before connecting Discord. A changed account or conflicting mapping stops startup with an error rather than silently transferring identity; review the saved mapping deliberately before relinking.

Selecting another terminal profile never transfers your Discord account to it. Discord accepts human one-to-one DMs. The owner stays selectable. Legacy profiles without this flag are selectable if they have no Discord link or belong to the owner. Matching display names never link accounts. Selecting a terminal name is identification, not authentication. Anyone able to use the local terminal can select that name.

## What she receives

[`memory/contacts.py`](../src/marionette/memory/contacts.py) resolves the sender and prefixes ordinary task messages with a labeled JSON metadata block containing `source`, `sender_id`, `display_name`, `contact_uuid`, `preferred_name`, and `timezone`, followed by the original message. The conversation layer adds `conversation_id` and the current contact notes. Terminal sender IDs use the selected profile's UUID; Discord sender IDs use the Discord account number. Thus Phat has the same contact UUID across both sources.

When an admitted Discord sender has no saved link, the main chat creates a UUID and links it to the numeric account. It uses a valid display name when available, falls back to `Discord <account-id>` and adds a numeric suffix when needed. These new Discord profiles are excluded from the terminal selector by default. The configured owner account keeps its existing mapping.

The main diagnostic logs record **Sender identity** with these fields. The normal transcript records profile selection, messages and replies. Identity metadata is counted before generation and retained with each user message. Nonempty [scratchpads](scratchpads.md) for the contact and Marionette travel with the current request only. The application handles `/clear` before adding metadata and clears only the originating conversation history, preserving profiles and pads.

Each terminal profile and each Discord sender has a separate history, using the same per-conversation budget and rollover policy. The current sender’s contact notes are supplied alongside this metadata on each ordinary message; general file-reading access is not implemented. Sender labels help the model interpret messages; they do not enforce permissions or guarantee that it interprets identity correctly. Access restrictions remain in code.

## Command permissions

`permissions.py` authorizes `/clear` only when the resolved sender's source/account matches the selected conversation key. Every contact can clear their own DM. Terminal `/clear` clears only that terminal conversation, even when its contact also uses Discord. No user-supplied target ID is accepted. A missing or mismatched identity cannot clear another history. An unrecognized slash command at the start of a terminal line shows help. Discord treats unrecognized commands as chat input. `conversation.py` finishes the previous preparation before switching conversations; `commands.py` then performs the authorized clear. The owner UUID still identifies the owner in the registry, but is no longer required to clear one's own history.

`/resetmemory` separately requires the resolved contact UUID and source/account to match the saved owner. It resets all local memory; see [live reset](reset-memory.md). `/exit`, Ctrl+C, and closing the terminal remain local lifecycle controls; selecting a profile is still not a secure login. Future service adapters must resolve identity and invoke the same permission check for privileged commands.

## Backup and maintenance

Stop main chat before editing or restoring this file. Back it up privately and restore it to the same location to retain UUIDs and account links. Do not delete it to clear a conversation: recreating it generates different identities. Invalid data fails visibly rather than resetting profiles. Names may be changed while preserving UUIDs; keep names unique. Preferred name and timezone can be edited here while chat is stopped. Direct manual edits must also set `updated_at` to an accurate offset-bearing timestamp; no file watcher or edit menu is added. Profile data is not committed to Git or included in any baseline tag. `baseline-v4` restores the current contact code; preserve the private JSON file separately to retain your UUIDs.

On opening a valid version-1 registry, `contacts.py` migrates it to schema 2. UUIDs, names, and ownership stay unchanged; each old `discord_id` moves into `linked_accounts`. Existing `created_at`, preferred-name, and timezone facts were not recorded in version 1, so they become null; `updated_at` records the migration time. Before replacing the original, migration saves its exact bytes as private `profiles.v1.backup.json`. An existing backup must match the source or migration stops for review. Invalid records and unsupported schema versions fail without overwriting the registry. Reopening schema 2 does not rewrite it.

The same-version JSON backup/restore, version-1-to-2 migration, retry after a failed write, and source mapping are covered by synthetic tests in `tests/core/memory/test_contacts.py`. No cross-database migration or memory restoration is implemented or claimed. Baseline V3 only understands version 1: before returning to it, stop chat and preserve the current registry separately, then restore the version-1 backup. That backup will not include later profile edits. The format remains portable JSON with explicit account provenance. `MARIONETTE_DATA_DIR` overrides the identity/config lookup root for isolated tests; it does not relocate other launcher files. Normal launches use the checkout's `data/` folder.

## Contact/soul path migration

With chat stopped, startup moves legacy `data/identities/` to `data/contacts/`, `data/characters/` to `data/contact_notes/`, and `data/self/` to `data/soul/`, renaming the soul's `identity.json` to `profile.json`. `data_migration.py` preserves file contents, UUIDs, revisions, and permissions; it creates no backup copies. Both old and new paths existing, or symbolic links, stop migration for review. Partial moves can be retried safely. `MARIONETTE_DATA_DIR` applies to this migration too.

The contact registry remains schema 2; sender metadata now uses `contact_uuid` and `contact_notes`. Historic log payloads and revision source labels remain unchanged. The terminology supports human or AI contacts, but Discord still accepts only human one-to-one DMs; this rename does not add an AI transport.
