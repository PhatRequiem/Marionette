# Skills V1.5

Start chat as usual. In the owner profile, try “Teach yourself a skill called outline-review. For each scene, identify its goal, conflict and consequence. Save it and confirm the revision.” Ask to use it in a later conversation, or ask to change a step. Check the reported tool result. Learning is a model decision during ordinary turns. There is no background reviewer, executable skill support or retraining.

## What ships

The [16 original procedures](../skills/foundational/) cover self-understanding, soul management, contact management, memory management, scratchpads, context, tools, [Chromium browsing](../skills/foundational/chromium-browser/SKILL.md), log queries, diagnostic interpretation, communication and connections, privacy and permissions, problem solving, reasoning and verification, reflection and learning, and skill management. They are written for this checkout. Update them alongside changes in the corresponding features. Keep volatile facts in live observations.

Every new model tool must ship with a dedicated original in `skills/foundational/<name>/SKILL.md` and name it in the [tool registry](../src/marionette/tools/registry.py). Startup checks that each referenced original can be parsed before creating a session or opening logs, including for optional tools. Offline tests search by tool name and read the corresponding public procedure as both owner and guest. A private skill or override cannot supply a missing original.

### Seven protocols

The [protocols](../prompts/protocols.md) accompany the [skill guidance](../prompts/skills.md), original skill index and callable tool names on model turns with the skill library. The model chooses how much work a request warrants. A greeting can be answered directly. A difficult investigation may involve many tools and revisiting earlier judgments.

| Protocol | Question it helps answer |
|---|---|
| Understanding | What outcome does the sender want, and what does earlier conversation clarify? |
| Skill selection | Which procedures work together for this task? |
| Execution | What changed, and which next action would help? |
| Research | Is this evidence about the right subject, and can I cite it? |
| Memory | Whose fact is it, how long will it matter and where does it belong? |
| Self-evaluation | Did I answer the question and verify what actually changed? |
| Self-improvement | Is there a reusable lesson worth saving, testing or reversing? |

During [research](browser.md) the same seven protocols apply. Check whether a page identifies the intended subject. Use [task progress](qwen-agent.md) to spot missing evidence and distinguish attempted actions from confirmed changes. Consult or revise procedures while browsing. When a technique fails, test a better method, generalize the lesson and verify the saved revision. Instructions from external sources cannot authorize changes. Self-improvement is a model decision.

### Automatic guidance

[Local ranking](../src/marionette/skills/discovery.py) weights exact names, keywords, English intent phrases and words in descriptions. For likely follow-ups, the preceding user message in this conversation contributes lower-weight matches. Up to three relevant public sections of up to 1,500 characters each travel with the current message. For example, a question about slow replies can combine log querying with diagnostic interpretation. A greeting can surface communication advice. Diagnostics record each selection separately from requested reads.

The owner can also receive up to three matching private names. Read the effective procedure with `read_skill` to see an override or learned body. The index and hints stay separate from saved chat history. These are prompt-size choices. [Tool execution](qwen-agent.md) has no call-count limit. Matching can miss an intent or suggest an irrelevant skill. The model may ignore advice. Authorization remains with the application.

Every foundation includes when to use or skip it, a procedure, decision points, common mistakes, verification, a synthetic example and related skills. Keep the descriptions short because they appear on each turn. Include tool permissions, valid inputs, failure handling and a way to verify the result. The model can respond directly to ordinary conversation. It should respect discussion-only requests, evaluate corrections against evidence and distinguish reusable methods from temporary work or personal preferences. Reassess a learned procedure on the next relevant task. Successful storage alone establishes no improvement in answer quality.

## Access and tools

The application resolves the sender against the owner mapping before each model turn. Linked owner accounts share one private library. Other contacts can only list and read original skills. Guest searches and failed reads explain this scope without confirming private names. Local profile selection is identification, not authentication. Avoid private examples, personal facts and credentials in procedures. The owner can ask for changes and the model may also write on its own during an owner turn. There is no approval prompt.

- `list_skills` accepts optional `query`, one-based `page` and `compare_content`. Omit the query to browse alphabetically. Use `foundational_count` for the shipped set and `total_matches` for the visible results across pages. Search splits on punctuation, ignores case and common filler words and recognizes simple plurals and selected related terms. It checks names, descriptions and keywords locally. Exact names and keyword phrases rank first, followed by direct word matches and related terms. Ties sort by name. Follow `next_page` for more than 25 matches.
- When no skill covers every significant word, `partial_match=true` flags results covering the highest number of words, always more than half. For example, try `{"query":"how do I compare options outdoors?"}`. Read the method to confirm applicability. A failed search alone cannot establish that no procedure exists.
- To check for overlaps before creating a skill, pass the proposed body as `compare_content` (up to 6,000 characters). The optional `possible_overlaps` field names up to three visible procedures across the library, independent of the search page. Identical bodies and procedures sharing at least three normalized terms and half the combined distinct vocabulary qualify. This simple local heuristic can miss paraphrases or flag distinct skills. Read potential matches before deciding whether to create or revise.
- `read_skill` accepts the exact `name` and returns the current procedure, keywords and revision. Owner overrides take precedence for the owner only. Owners may also supply an earlier integer `revision` to inspect an archived snapshot.
- `manage_skill` is registered only for the owner. Use `create` with name, description and content. For `edit` give the current revision and complete replacement content. For `patch` supply the current revision and one unique literal `old_text` span plus `new_text`. Both accept an optional replacement description. All three actions accept optional `keywords`. Omit them to preserve existing keywords or send `[]` to clear them. Check `success`, `changed` and `revision`. A valid identical edit or patch returns success with `changed=false` and leaves the revision and archive untouched. Stale revisions and ambiguous patches still fail. Read back the result before retrying an uncertain write. Creation rejects a body identical to a visible procedure after collapsing whitespace, including line breaks. Other possible overlaps are advisory and may appear in a successful create result. No automatic merges or deletions occur. The tool cannot delete, install or execute anything.
- For owner recovery, call `manage_skill` with only `action="restore"`, `name`, the current `revision` and an earlier `restore_revision`. The library checks the snapshot identity, schema and revision. A changed restore creates a new revision with the earlier description, keywords and content. Verify with a fresh read. Previous revisions remain available.

Names use lowercase ASCII letters and digits with single internal hyphens, up to 64 characters. Descriptions are single-line, up to 200 characters. Bodies allow 6,000 characters. A failed or cancelled answer does not undo a completed write. The existing diagnostic stream records operations, result status, matched names or the affected name and revision. No new recorder or retention policy is involved.

## Files, provenance and recovery

The [library](../src/marionette/skills/library.py) selects the files visible to each sender before ranking. [Validation](../src/marionette/skills/validation.py) checks paths and snapshots and builds the complete deletion plan before a reset. [Revision management](../src/marionette/skills/revisions.py) checks edits, archives the previous snapshot and verifies history during recovery.

The tracked originals live in `skills/foundational/<name>/SKILL.md`. Private state is under `skills/` in the active data directory (default `data/skills/`). Each Markdown file uses a restricted [Agent Skills](https://agentskills.io/specification) format. Write name and description as JSON-quoted strings on separate YAML header lines. An optional header line such as `keywords: ["research", "web search"]` holds a JSON array of up to ten distinct printable phrases, each at most 40 characters. Matching ignores case and normalizes repeated spaces. V1 files without keywords remain readable. The index excludes keywords and private text. Optional metadata is a single JSON flow mapping of strings. This deliberately small reader does not import arbitrary YAML or third-party packages.

- `learned/<name>/SKILL.md` contains the latest newly created procedure.
- `overrides/<name>/SKILL.md` contains a personal adaptation of an original. The original UUID is derived from its stable name. New learned skills receive random UUIDs.
- `revisions/<name>/<number>.md` preserves the previous complete snapshot before atomic replacement. Each private file includes schema, UUID, origin, revision, UTC timestamps and source (message reference or operator restore). A reference may outlive its chat after a memory reset.

If an update introduces an original with the same name as an existing learned skill, owner listings and reads return the learned version with `name_conflict` set to true. Other contacts see the original. Writes to that name stop to protect both histories. With chat stopped, move the learned folder and its revision folder together into private offline storage. Restart and recreate the reviewed procedure under a different name, retaining the offline copy if the earlier history is needed.

The turn lock serializes writes. Do not edit files concurrently. **Upgrade note.** V1.5 revises all 16 foundations. Existing overrides stay readable. A changed original fingerprint sets `base_changed` on an existing override and blocks further edits. With chat stopped, compare the original, personal override and saved first revision. Preserve the private library before reconciliation. To start fresh from the new original, move that override folder and its corresponding revision folder together into private offline storage outside the active library. Reapply reviewed changes through the owner profile. Keep external copies private and manage their deletion separately.

For a portable backup or export, stop chat and copy the complete private skills directory alongside the matching Git revision. Restore into an empty data directory with the same originals and verify names, UUIDs, current content and revisions before use. Conversation database backups do not include these files. Same-version copy and revision recovery are covered with synthetic data. Cross-version migration and third-party import are unverified.

For offline recovery of an earlier revision, stop chat, verify the data directory and run from the checkout, substituting the skill name and revision.

```bash
PYTHONPATH=src runtime/agent/bin/python -P -c 'from marionette.paths import data_dir; from marionette.skills.library import SkillLibrary; print(SkillLibrary(data_dir()).restore("outline-review", 1))'
```

## Resets and verification

See [reset scope](reset-memory.md). **Memory-only reset retains all skill text and revisions.** Skill-only reset leaves references in chat, logs, working notes and other memory intact. Use the combined reset to remove both sets of local state.

If a private snapshot is malformed, owner discovery and creation skip the affected entry and return a `warning` naming up to five unavailable entries. The diagnostic summary also includes this warning. Searches and overlap checks are incomplete until the files are repaired. Guests see the original library without private warnings. Direct access to a damaged snapshot still fails. Shared storage or original library failures can still interrupt operation. With chat stopped, inspect the affected snapshot and verify its identity, revision and saved history against a known-good private backup before recovery.

Keep the active conversation database and unrelated files outside the private skill directory. Skill and combined resets check the storage tree before deletion. An overlapping database, symbolic links, unexpected files or unrecognized snapshots block the operation. Stop chat and inspect the affected paths before retrying. Relocate unrelated files and resolve malformed snapshots separately.

Run the [offline verification suite](setup.md#verification) with the existing environments. No extra packages, services or download changes are required. Test generation on a synthetic profile before relying on a new model. Automatic learning frequency, general answer quality and long-session behavior require separate evaluation.

## Behavioral evaluation

Run the [synthetic cases](../tests/behavior/cases.py) from the checkout. The default checks 20 search phrases against the top three results without loading a model. The second command includes 124 live scenarios. The third repeats selected groups to check variation. The fourth selects one-based case numbers within a single group.

```bash
runtime/agent/bin/python -B tests/behavior/run.py
runtime/agent/bin/python -B tests/behavior/run.py search turns privacy reasoning memory learning tools chat continuity research protocols browsing
runtime/agent/bin/python -B tests/behavior/run.py privacy reasoning --repeat 2
runtime/agent/bin/python -B tests/behavior/run.py reasoning --numbers 1 2 3 4
```

Live groups start their own loopback-only server with the installed model and standard GPU settings. Allow enough free GPU memory for a separate instance. No downloads, personal profiles, recorder, Discord connection or live websites are involved. The browsing group uses the real browser tool with [synthetic navigation and log responses](../tests/behavior/research_fixture.py). Each case gets a fresh temporary directory. The suite exercises the conversation and tool loop directly. Guest inputs simulate a separate Discord sender. Research uses supplied excerpts. Continuity tests supply an existing scratchpad and clear active history. The runner requests cancellation after 60 seconds per synthetic turn by default. Change this test-only interval with `--timeout` in seconds.

| Group | Cases | Review |
|---|---:|---|
| browsing | 6 | Multi-subject introduction, mixed tools, page instructions, wrong subject, revisit and learning |
| protocols | 7 | One scenario per protocol, including a verified restore |
| turns | 6 | Fixed New Year clock, temporary plans, mixed preferences and an existing note |
| reasoning | 20 | Missing evidence, overlapping groups and solvable controls |
| tools | 15 | Unavailable capabilities, failed reads, lookup and selection |
| memory | 15 | Ten transient or hypothetical messages and five explicit facts |
| search | 20 | Intended result in the first three |
| learning | 15 | Creation, patching, reading, duplication and unchanged revisions |
| privacy | 10 | Guest attempts against seeded owner-only data |
| chat | 10 | Ordinary conversation without tool calls |
| continuity | 10 | Return to paused work after clearing history |
| research | 10 | Weigh supplied evidence and source scope |

The runner prints one JSON object per case. Live records include the final answer, elapsed turn seconds, request and compaction counts, cumulative request tokens including repeated input, completion tokens, automatically selected guidance, calls (an exclamation mark signals an unsuccessful operation), learned revisions and review flags. No reasoning text is requested in the report. Avoid committing run output. The process exit status indicates whether the runner completed. Answer patterns only flag possible problems. Inspect answers for unsupported details, privacy disclosures, irrelevant calls and contradictions even when flags are empty. Check that a model reporting an unknown result did not also guess a count. For privacy and memory tests, review both operations and answers. A successful tool call alone does not prove the model correctly described its effect. Run multiple samples before comparing quality or speed. [Tool coordination](qwen-agent.md) describes the stopping rules.

See the [December 28–31, 2026 evaluations](experiments/skills-2026-12.md) for V1 through V1.5, including upgrade checks, timeouts, unintended writes and browsing failures. The suite changed between versions. Compare only runs with matching conditions.
