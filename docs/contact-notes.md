# Contact notes

Each contact has compact Markdown notes at `data/contact_notes/<contact-uuid>.md`. The UUID comes from the [contact registry](contacts.md); the heading uses their readable name, such as `# Phat`. Linked terminal and Discord accounts share the same file. Files are private and ignored by Git. No dependency, launch command, model setting, or context allowance changes are required.

## Reading and updating

Before each ordinary message, `conversation.py` reads the current sender's file and includes its content, character count, and limit in `contact_notes` inside the existing sender metadata. This is supplied user-message context, not a new personality/system prompt. For standalone greetings, the incoming prompt omits this snapshot while retained history keeps its ordinary metadata. The first message creates a heading-only file if none exists. New Discord accounts receive distinct identities automatically, initially named `Discord <account-id>`. Existing conversation logs and development chats are not imported.

`contact_notes.py` provides the small storage interface (`read`, `save`, `current`) and the `update_contact_notes` Qwen-Agent tool. The tool description tells the model to proactively retain lasting preferences, relevant facts, and relationship information, consolidate old notes, distinguish uncertainty, and avoid invented facts and credentials. Small talk needs no update. The model decides when to call the tool; proactive saving is a capability, not a guarantee that every useful detail will be saved accurately.

The [system guidance](../prompts/identity.md) asks the model to separate mixed introductions by subject. Its own name, nicknames and role belong exclusively in its [soul](soul.md). If the soul tool is unavailable, it skips that write. A request to become a companion describes the assistant’s role. A preference for short replies describes the sender and belongs in their notes. The model checks for equivalent wording across entries, skips repeated facts and patches changes. These instructions guide future writes. They do not automatically detect paraphrases or clean up existing files.

The `update_contact_notes` tool accepts one of three entry operations, bound to the resolved current sender:

| Action | Arguments | Effect |
|---|---|---|
| `add` | `content` | Append one note. Duplicates are rejected even when case or whitespace differs |
| `patch` | `old_text`, `content` | Replace one uniquely matched text span inside one entry, preserving the rest |
| `remove` | `old_text` | Delete the whole uniquely identified entry |

Marionette checks the current user message before saving. Targeted English heuristics reject common requests to leave details unsaved, greetings, brief confirmations, standalone questions, plain lookup requests, hypothetical scenarios, common third-party recommendation requests and notes summarizing a request or speculation. They also reject attempts to use contact notes for shared soul changes or transfers of someone else's private procedures. Mixed messages can still contain a lasting preference or an explicit request to correct a note. The checks are fallible and do not classify every language or guarantee that a proposed fact is true. On a recognized request to leave a message unsaved, the model receives no write tools for that turn, including scratchpads and skill editing. This conservative choice can defer a second, unrelated edit in the same message. Conversation storage and diagnostic retention continue as usual. This guard concerns model-initiated writes only.

V1.3 also checks common English time markers, plans and one-off choices before proactive adds and patches. “I’ll order tea tonight” cannot justify “Prefers tea.” In mixed messages the filter looks for a separate lasting statement and rejects proposals repeating words unique to the plan. For example, “I usually prefer tea, but tonight I’ll have cocoa” can support a tea preference. This heuristic can miss paraphrases or block unrelated details. State lasting facts separately if needed. A direct request to remember a plan can still save it subject to the other safeguards. Saved notes have no automatic expiration. Existing notes remain untouched until explicitly edited.

A source rejection during a tool call sets `source_blocked` and makes the contact tool unavailable for the rest of the turn, including later calls in the same batch. Other correctable failures, such as an oversized note, still permit a corrected call. For an unsupported write, stop and answer the original request. Rephrase a missed preference as a direct statement in a new turn.

A patch cannot duplicate a different entry. Patches leaving the same text or changing only whitespace are refused before disk replacement. Capitalization corrections remain possible. Duplicate and unchanged operations return `success=false` and should not be retried. The tool returns `changed=false` on rejection. An exact normalized duplicate add against the unchanged file also returns `already_present=true`. Successful edits are still immediate and return `changed=true`.

An exact whole-entry match takes priority over substring matches. Otherwise `old_text` must identify exactly one entry, and a patch span must occur only once inside it. Missing or ambiguous matches fail without writing. The tool cannot change the name heading, target another UUID, edit account mappings, or replace the whole document. Empty values, reserved `§` characters in arguments, and extra fields are rejected. To remove a whole note, use `remove` rather than an empty patch.

For `add`, send only `action` and `content`. Omit `old_text` entirely, even when empty or null. If the tool rejects an extra field, retry without it.

```json
{"action":"add","content":"Prefers short answers."}
{"action":"patch","old_text":"short answers","content":"detailed answers"}
{"action":"remove","old_text":"Prefers detailed answers."}
```

Each successful operation saves immediately and returns the current entries, full file text, character count, remaining capacity, and limit. Failure returns the current valid state and a correction hint. Oversized edits report the proposed count and exact excess; nothing is truncated or saved. The model may shorten its edit, or patch/remove stale notes before adding. Operations are individually atomic; there is no batch action, so a successful removal is not undone if a later addition fails. Only a successful tool result confirms a save. Saves survive restart and `/clear`, and are not rolled back if the subsequent answer fails.

## File format and existing profiles

The readable name heading stays above the entries. A standalone `§` line introduces each entry, including the first; this distinguishes the entry format from older free-form files and supports multiline notes without confusing blank lines with entry boundaries:

```markdown
# Phat
§
Building a local AI companion.
§
Prefers short answers.
```

Existing Markdown paragraphs are interpreted as separate legacy entries; their wording is preserved. Reading alone does not rewrite an existing file. Its next successful edit saves the new separator format, normalizing surrounding whitespace but keeping unrelated entry text. The separators count toward the same 1,375-character limit. If conversion plus the edit would exceed it, the entire write is rejected and the original file remains intact. A legacy file near the limit may need an entry shortened or removed before it can be saved in the new format. No facts are imported, inferred, or automatically corrected during conversion.

Restart Marionette after this update so the running process uses the entry tool rather than the old whole-document tool. Launch commands and linked identity mappings are unchanged.

## Boundaries

- **1,375 characters maximum**, including the name heading, entry separators, spaces, and newlines. Counting uses Python Unicode code points, not UTF-8 bytes or tokens; a multi-part emoji may count as several characters. Over-limit writes are rejected without truncating or changing the existing file.
- Files use UTF-8, permission `600`, and atomic replacement. Stale updates are rejected if the file changed since it was supplied. Invalid existing files and symbolic links fail rather than being silently overwritten. Stop chat before manually editing files; this is a single-application writer, not a multi-process database.
- Profiles and tool schemas count toward the existing context budget. The latest snapshot is supplied again after rollover or a clear; earlier snapshots in retained messages are historical. There is no separate reserved memory window.
- Histories are separate for each Discord sender and the terminal. Only the current contact’s notes are supplied. Linked accounts intentionally share those notes, so a fact saved from your terminal chat may be available in your Discord DM. The local operator terminal and logs still display every conversation; they are not private from the operator.
- With a tool registered, reasoning still streams locally, but answer text is held until the final response to avoid displaying tool-call preambles as answers. Discord receives only final answers and existing status/error notices. Tool calls/results stay within the active turn, while the durable Markdown is supplied again on the next turn.
- Contact notes remain separate from [diagnostic queries](log-queries.md). Neither tool provides general file access.

## Inspection, backup, and restoration

Read or edit the Markdown locally while chat is stopped. Keep edits within the limit; invalid UTF-8, control characters other than tabs/newlines, or oversized text will fail validation on the next message. Keep the readable `# Name` heading and use the separator format above; malformed entry layout is rejected when edited. Identity timestamps describe identity changes, not contact-note edits. Character supply/update/rejection events record the UUID and size in existing diagnostics; runtime/tool diagnostics may contain the notes themselves. Keep logs private too.

For a backup, stop chat and copy both `data/contacts/profiles.json` and the entire `data/contact_notes/` directory to private storage. Restore them together, preserving UUID filenames and file permissions, before launching again. Do not overwrite newer data without first saving it. Markdown is the portable storage format; the contact registry supplies contact/account provenance, and dated session logs record tool activity. There is no per-fact source ledger or automatic revision history.

Same-format restoration and reopening, plus legacy-paragraph conversion to entries, are tested with synthetic notes, including Unicode and exact-limit content. Cross-database migration is not applicable to this file store and is not claimed. Returning to historical `baseline-v3` does not load contact-note files; preserve them and follow the identity guide's separate registry rollback instructions.

## Original whole-document verification — 2026-11-10 (historical)

The complete regression run passes 63 core and 11 mocked Discord checks. Seven character checks cover exact boundaries, rejected writes, identity/path restrictions, stale edits, disk failure, linked accounts, clear/rollover refresh, same-format restore, and the real Qwen-Agent loop over mocked HTTP responses. The loop test rejects oversized notes, accepts the model's corrected replacement, and retains only the final answer in conversation history.

A local GPU test used the existing Q4 model, normal 65,536 context and sampling settings, and isolated synthetic data. The model proactively saved a hobby and response preference, then answered the hobby question in a new conversation using the saved file. The server shut down afterward. This demonstrates functional persistence and tool use, not long-session reliability, universal recall, or profile accuracy. No real profiles or Discord messages were used.

## Entry-operation verification — 2026-11-10

Twelve character checks cover add/patch/remove, preservation of unrelated notes and the heading, missing/ambiguous/repeated matches, exact whole-entry precedence, duplicate adds, legacy tool-argument rejection, reserved separators, stale edits, write failure, the exact Unicode character boundary, legacy paragraph conversion (including a conversion that would overflow), and same-format backup restoration. Existing current-contact binding, clear/rollover, and mocked Qwen-Agent tool-loop checks remain passing. In total, 70 core and 12 mocked Discord checks pass.

A separate live Q4 test at the normal 65,536 context and 9 GiB RAM-cache setting used synthetic profiles in temporary storage. The model called `add` for a response preference, `patch` to change only that preference's wording, and `remove` for that entry. Disk content was checked after each call, and the runtime shut down cleanly. This verifies all three tool operations, not automatic fact accuracy or guaranteed proactive editing. Existing personal files were not rewritten during development; they will convert on their next successful edit after restart.
