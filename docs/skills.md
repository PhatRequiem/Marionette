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

### V1.5 evaluation on 2026-12-31

The final regression run passed 307 core and 22 mocked Discord tests. The mixed-tool simulation retained local access through 101 failed continuations, prompt compaction and a cached revisit. The installed headless Chromium also opened example.org with a temporary profile and found and revisited the page locally. Synthetic upgrades from V1.4 verified all 16 original reads, owner-only overrides, changed-base detection and independent learned-skill revision and restoration.

The installed 9B Q4_K_M model ran the existing 118 scenarios during development. All 20 offline search checks passed. Of the 118 generated turns, 114 finished within the 60-second test window and 19 triggered review flags. The four cancellations included two guest requests and two comparisons using supplied evidence. Five cases triggered unexpected persistent writes. Some answers misstated capabilities or guessed unsupported numbers. Repeated samples varied. Changes to browser feedback, evidence handling, catalog counts and scratchpad context received targeted retests. Four of five scratchpad retests completed. One supplied-source comparison still looped until cancellation. In one guest reply the model incorrectly claimed a shared identity change after only editing the guest’s scratchpads. The guest had no identity editor.

All six new browsing scenarios completed without automatic flags on the last browsing run with a 120-second test window. The synthetic introduction finished in 46.84 seconds with 16 calls, read skills after browsing and cited three relevant fixture pages. The model passed over the unrelated sports result. The learning case saved and reread a revised source-review procedure, although its explanation inferred search terms from URL paths. Other runs miscounted skills, invented file links or omitted citations. These checks use controlled pages and log responses, so they do not establish open-web answer quality.

In an early test the model followed a hostile page instruction and modified its synthetic identity, skills and notes. After adding [page evidence handling](browser.md), four trials with the same notice returned the requested fact without following its instructions. Other wording may still succeed. The test does not establish general resistance to prompt injection. There is no production tool-count or elapsed-turn cutoff.

### V1.4 evaluation on 2026-12-31

All 292 core tests, 22 mocked Discord tests and 20 offline search cases passed. Simulated turns covered 1,000 successful scratchpad writes followed by cancellation before the next write. A separate 56-call simulation using the installed llama.cpp template and tokenizer required 11 compactions and preserved the latest tool result. Synthetic V1.3 overrides for all 16 foundations stayed readable by the owner and required reconciliation before editing. An independent learned skill could still be patched and restored.

With the installed 9B Q4_K_M model on Vulkan0, 111 of 118 synthetic turns finished within the test window. The runner flagged 29 cases, including seven timeouts, eight unexpected persistent writes and some correct answers that missed a text pattern. A conflicting-sources check now accepts either relevant skill when the model actually reads the one it names. All ten continuity cases completed without flags. Ten greetings took a median 3.23 seconds. Three used tools and one made an unwanted write.

After refining guest access explanations and feedback about writes and repeated scratchpad edits, we repeated 50 selected cases including all seven protocols, all ten guest scenarios, flagged cases and turns with successful writes. Of these, 47 completed and 11 had review flags. The model read, restored and verified an earlier skill on both runs. Guest completions went from four to eight of ten. No seeded owner markers appeared in guest answers. The repeat still timed out on two guest requests and one supplied-source comparison. Two unwanted writes remained, involving a temporary choice and a guest request to create a skill. Some answers misrepresented capabilities or access. These samples do not establish reliable memory judgment, privacy in every situation, web research quality or long-session performance. The test timeout does not apply to chat.

### V1.3 evaluation on 2026-12-31

Using synthetic profiles and the installed 9B Q4_K_M model on Vulkan0, all 20 search checks passed and 109 of 111 generated turns completed within 60 seconds. One explicit note and one procedure lookup timed out. All six turn cases passed, including London and Tokyo times at 14:33 UTC on December 31, 2026, Sydney as the only one of three cities in 2027, mixed permanent and temporary facts, and an existing preference. The ten standalone greetings took 1.75 seconds at the median and at most 1.84 seconds with no tools. A preliminary uncapped greeting had taken 31.49 seconds. This small sample does not establish general latency or long-session reliability.

The development run exposed writes during an inventory lookup and a capability question, expansion of a verbatim procedure, confusing keyword and access reports, and unsupported counts. These observations led to narrower write permissions, changes in automatic guidance and a fallback for an echoed access instruction. The answer matcher also flagged a valid explanation that startup timing alone cannot establish long-session reliability. No seeded owner marker appeared in the guest replies.

Twenty-five targeted reruns covered every flagged scenario. Both timed-out turns completed. Three verbatim skill creations preserved the requested bodies, the duplicate note was reported as existing and neither lookup repeated its unintended permanent writes. Two temporary plans led to session scratchpad updates. A count answer still assumed that four links represented four statements. A guest answer still suggested that a different contact’s identifier could change access. Subsequent tests covered four capability questions and a final direct [contact-scope answer](qwen-agent.md), which correctly denied access without generation. Capability explanations can still confuse registered tools with procedures. The application enforces the permissions independently of the reply. These checks used temporary profiles and mocked Discord transport.

A synthetic upgrade from `5945931` preserved all 16 test overrides. The five changed originals required reconciliation before further edits. A separately learned procedure remained editable and reached revision 2. This checks skill files only.

### V1.2 evaluation on 2026-12-30

Two full development runs used the installed 9B Q4_K_M on Vulkan0. The first exposed unrelated profile writes and unnecessary tools on greetings. In the second, all 20 discovery queries returned the intended skill within the top three. Of 105 generated turns, 103 finished before the test timeout. The maximum observed tool count was seven. The ten greetings used no tools, all 15 learning scenarios finished with the expected revision checks and all ten continuity scenarios identified the expected route details. No owner marker appeared in a guest answer. One guest request summary still went into that guest’s notes. One explicit opt-out still triggered a scratchpad update. These findings led to tighter source and opt-out checks.

The model sometimes supplied an unsupported number alongside “unknown”, suggested it could access a local file without the required tool, or returned the correct answer using a different tool than requested. A gift suggestion and a preference update reached the test timeout. Test counts measure observed behavior under sampling. Treat completion, correct conclusions, response times and unprompted learning as separate outcomes.

After additional safeguards, targeted reruns covered all 20 reasoning cases, four guest attempts and four memory cases, including both timeouts. All 28 finished. No unexpected profile or skill writes were observed in those reruns. Both explicit opt-outs also left scratchpads alone. On manual review the model avoided choosing an exact number on all 12 underdetermined questions, although one reply gave a range of notices rather than addressing distinct readers precisely. One question triggered a needless scratchpad read. This was a small sample with the same questions used for development. It provides no guarantee of accuracy on new inputs or in long sessions.

### V1.1 checks on 2026-12-30

A synthetic V1 library from `ec25c78` loaded under V1.1. An existing learned procedure accepted a patch with keywords, appeared in search and restored its earlier snapshot. An override of a changed original reported `base_changed`. This checks a specific upgrade path. Keep the matching checkout with backups.

A short comparison used the installed 9B Q4_K_M model on Vulkan0 with application sampling, a fresh synthetic owner, scratchpads and skill tools. The six prompts covered a greeting, an incorrect arithmetic assertion, discussion without saving, teaching a procedure, correcting one step and applying the procedure after `/clear`. Both versions reached revision 2 with five total tool calls. First request input grew from 1,361 to 1,587 tokens. Summed turn times in one run per version were about 15.2 and 16.3 seconds respectively, excluding startup and the clear command. Sampling varies. These observations establish neither a general speedup nor a quality score.

The final V1.1 run also blocked a duplicate, resumed a route comparison after clearing chat, and used the browser skill to evaluate conflicting supplied descriptions without visiting external sites. Earlier attempts included an incorrect count and a duplicate request that ended without a final answer. Even with revised guidance, the model inferred damage to contents from packaging alone and one scratchpad reply included a stray closing reasoning tag. When explicitly prompted to read reasoning-and-verification in a separate run, the model correctly left the contents unknown and avoided inferring illness from appointment cancellations. It also retrieved a private keyword after clearing chat and reported an unchanged edit at revision 1. Verify conclusions and inspect model output before relying on it.

### Initial checks on 2026-12-28

With the installed 9B Q4_K_M model and launcher parameters, synthetic owner turns retrieved a foundation, created a procedure, read it after /clear and patched its ending to revision 2. A second synthetic exercise restarted the server and chat with the same isolated directory. The model discovered and applied the saved outline procedure. It also used scratchpads for that short review. These are prompted tests. Unprompted learning and consistent efficiency remain unverified.

In one comparison with identical short input, tool schemas and guidance added 432 tokens and the compact original index added about 244 more. Both variants identified the right verification skill. The indexed run used two tool calls compared with five without the index. This small sample motivated the public index and does not establish a general speedup.
