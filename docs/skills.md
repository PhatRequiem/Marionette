# Skills V1

Start chat as usual. In the owner profile, try “Teach yourself a skill called outline-review. For each scene, identify its goal, conflict and consequence. Save it and confirm the revision.” Ask to use it in a later conversation, or ask to change a step. Check the reported tool result. Learning is a model decision during ordinary turns. There is no background reviewer, executable skill support or retraining.

## What ships

The [16 original procedures](../skills/foundational/) cover self-understanding, soul management, contact management, memory management, scratchpads, context, tools, [Chromium browsing](../skills/foundational/chromium-browser/SKILL.md), log queries, diagnostic interpretation, communication and connections, privacy and permissions, problem solving, reasoning and verification, reflection and learning, and skill management. They are written for this checkout. Update them alongside changes in the corresponding features. Keep volatile facts in live observations.

The system prompt includes short [usage guidance](../prompts/skills.md) and an index of original names and descriptions (up to 25). Skill bodies and private descriptions are retrieved on demand. Guidance is advisory. Authorization and registered capabilities remain application decisions. Intermediate tool results count against the existing per-request budget and are omitted from subsequent turn history.

## Access and tools

The application resolves the sender against the owner mapping before each model turn. Linked owner accounts share one private library. Other contacts can only list and read original skills. Local profile selection is identification, not authentication. Avoid private examples, personal facts and credentials in procedures. The owner can ask for changes and the model may also write on its own during an owner turn. There is no approval prompt.

- `list_skills` accepts an optional `query` and one-based `page`. All whitespace-separated search terms must occur in the name or description, ignoring case. Follow `next_page` for more than 25 matches. Search scans files locally.
- `read_skill` accepts the exact `name` and returns the current procedure and revision. Owner overrides take precedence for the owner only.
- `manage_skill` is registered only for the owner. Use `create` with name, description and content. For `edit` give the current revision and complete replacement content. For `patch` supply the current revision and one unique literal `old_text` span plus `new_text`. Both accept an optional replacement description. Check `success` and the new revision. The tool cannot delete, install or execute anything.

Names use lowercase ASCII letters and digits with single internal hyphens, up to 64 characters. Descriptions are single-line, up to 200 characters. Bodies allow 6,000 characters. A failed or cancelled answer does not undo a completed write. The existing diagnostic stream records operations, result status, matched names or the affected name and revision. No new recorder or retention policy is involved.

## Files, provenance and recovery

The tracked originals live in `skills/foundational/<name>/SKILL.md`. Private state is under `skills/` in the active data directory (default `data/skills/`). Each Markdown file uses a restricted [Agent Skills](https://agentskills.io/specification) format. Write name and description as JSON-quoted strings on separate YAML header lines. Optional metadata is a single JSON flow mapping of strings. This deliberately small reader does not import arbitrary YAML or third-party packages.

- `learned/<name>/SKILL.md` contains the latest newly created procedure.
- `overrides/<name>/SKILL.md` contains a personal adaptation of an original. The original UUID is derived from its stable name. New learned skills receive random UUIDs.
- `revisions/<name>/<number>.md` preserves the previous complete snapshot before atomic replacement. Each private file includes schema, UUID, origin, revision, UTC timestamps and source (message reference or operator restore). A reference may outlive its chat after a memory reset.

If an update introduces an original with the same name as an existing learned skill, owner listings and reads return the learned version with `name_conflict` set to true. Other contacts see the original. Writes to that name stop to protect both histories. With chat stopped, move the learned folder and its revision folder together into private offline storage. Restart and recreate the reviewed procedure under a different name, retaining the offline copy if the earlier history is needed.

The turn lock serializes writes. Do not edit files concurrently. A changed original fingerprint sets `base_changed` on an existing override and blocks further edits. With chat stopped, compare the original, personal override and saved first revision. Preserve the private library before reconciliation. To start fresh from the new original, move that override folder and its corresponding revision folder together into private offline storage outside the active library. Reapply reviewed changes through the owner profile. Keep external copies private and manage their deletion separately.

For a portable backup or export, stop chat and copy the complete private skills directory alongside the matching Git revision. Restore into an empty data directory with the same originals and verify names, UUIDs, current content and revisions before use. Conversation database backups do not include these files. Same-version copy and revision recovery are covered with synthetic data. Cross-version migration and third-party import are unverified.

To recover an earlier revision as a new revision, stop chat, verify the data directory and run from the checkout, substituting the skill name and revision.

```bash
PYTHONPATH=src/marionette runtime/agent/bin/python -c 'import os; from skills import SkillLibrary; print(SkillLibrary(os.environ.get("MARIONETTE_DATA_DIR") or "data").restore("outline-review", 1))'
```

## Resets and verification

See [reset scope](reset-memory.md). **Memory-only reset retains all skill text and revisions.** Skill-only reset leaves references in chat, logs, working notes and other memory intact. Use the combined reset to remove both sets of local state.

Keep the active conversation database and unrelated files outside the private skill directory. Skill and combined resets check the storage tree before deletion. An overlapping database, symbolic links, unexpected files or unrecognized snapshots block the operation. Stop chat and inspect the affected paths before retrying. Relocate unrelated files and resolve malformed snapshots separately.

Run the [standard test suites](discord.md) with the existing environments. No extra packages, services or download changes are required. Test generation on a synthetic profile before relying on a new model. Automatic learning frequency, general answer quality and long-session behavior require separate evaluation.

### Initial checks on 2026-12-28

With the installed 9B Q4_K_M model and launcher parameters, synthetic owner turns retrieved a foundation, created a procedure, read it after /clear and patched its ending to revision 2. A second synthetic exercise restarted the server and chat with the same isolated directory. The model discovered and applied the saved outline procedure. It also used scratchpads for that short review. These are prompted tests. Unprompted learning and consistent efficiency remain unverified.

In one comparison with identical short input, tool schemas and guidance added 432 tokens and the compact original index added about 244 more. Both variants identified the right verification skill. The indexed run used two tool calls compared with five without the index. This small sample motivated the public index and does not establish a general speedup.
