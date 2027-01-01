# Tool coordination and personal memory, November 10–11, 2026

These checks used the earlier Q4 configuration. Each test count belongs to a particular change. The suites overlap, so the totals cannot be added together. The [current coordinator](../qwen-agent.md) and [access rules](../contacts.md#command-permissions) have since changed.

## Qwen-Agent before contact notes

November 10, 2026. 52 core and 11 mocked Discord checks passed. The suites covered normal streaming, reasoning separation, unchanged background preparation, command permissions, identities, launcher lifecycle, and shared-library paths. A synthetic tool test drove the real Qwen-Agent loop over mocked HTTP, verified tool-result delivery to a second model request and confirmed that only the final answer entered history. The loop rejected unknown tools, incomplete or truncated calls, and oversized follow-up prompts. The live launcher had no synthetic tools.

Full setup verified and reused the existing shared runtime/model and all 68 locked Python packages. A normal 65,536-context GPU session displayed reasoning, answered `2 plus 2 equals 4.`, recorded 124 prompt/841 completion tokens, and shut down cleanly. A separate 8,192-context run exposed only the synthetic test tool. The real Qwen model called it with `coordination-test`, received its result, and gave a final answer. The server stopped cleanly. No personal histories, live Discord DMs, or production tools were used. Regression tests covered background preparation. This change had no new forced GPU rollover test. These checks left improvements in model quality and long-session reliability unverified. [Baseline V3](../archive/baseline-v3-2026-11-09.md) remained a fixed historical recovery checkpoint.

## Whole-document contact notes

November 10, 2026. The complete regression run passed 63 core and 11 mocked Discord checks. Seven checks of the original character files covered exact boundaries, rejected writes, identity/path restrictions, stale edits, disk failure, linked accounts, clear/rollover refresh, same-format restore, and the real Qwen-Agent loop over mocked HTTP responses. The loop test rejected oversized notes, accepted the model's corrected replacement and retained only the final answer in conversation history.

A local GPU test used the existing Q4 model, normal 65,536 context and sampling settings, and isolated synthetic data. The model proactively saved a hobby and response preference, then answered the hobby question in a new conversation using the saved file. The server shut down afterward. The test demonstrated persistence and tool use. Long-session reliability, universal recall and profile accuracy remained unverified. No real profiles or Discord messages were used.

## Contact note entry operations

November 10, 2026. Twelve checks of the character files covered add/patch/remove, preservation of unrelated notes and the heading, missing/ambiguous/repeated matches, exact whole-entry precedence, duplicate adds, legacy tool-argument rejection, reserved separators, stale edits, write failure, the exact Unicode character boundary, legacy paragraph conversion (including a conversion that would overflow), and same-format backup restoration. The current-contact binding, clear, rollover and mocked Qwen-Agent loop checks also passed. In total, 70 core and 12 mocked Discord checks passed.

A separate live Q4 test at the normal 65,536 context and 9 GiB RAM-cache setting used synthetic profiles in temporary storage. The model called `add` for a response preference, `patch` to change only that preference's wording, and `remove` for that entry. Disk content was checked after each call, and the runtime shut down cleanly. All three operations worked. The run left automatic fact accuracy and proactive editing unverified. The test left existing personal files unchanged. Conversion was deferred to the next successful edit after restart.

## Discord before history separation

November 10, 2026. The open-DM suite passed 64 core and 12 mocked Discord checks, including first-sender registration and reopening, separate contact-note files, shared conversation history, per-channel duplicate filtering, bot/group/server rejection, and owner-only `/clear`.

The [separate conversation test](conversation-cache-2026-11-10.md) followed later on November 10. It exercised linked terminal and Discord identities with real generation and simulated transport. For current behavior see [Discord conversations](../discord.md#conversations).

## Soul edits and migration

November 11, 2026. 124 core and 13 mocked Discord checks passed. A live Q4 GPU test used isolated synthetic storage, started without custom system context, set both a name and description through the real tool, preserved the UUID and blank starting revision, recalled the saved description in a separate Discord-routed conversation, and reopened the saved data. No live Discord messages or test content in real profiles were used. The test explicitly requested the edit, leaving spontaneous tool use unverified.

After the contact and soul rename, 127 core and 13 mocked Discord tests passed, including legacy path migration, SQLite contact-column migration, and renamed tool calls through the Qwen-Agent loop. These checks do not establish that proactive soul updates or trait attribution are reliable. See [path migration](../contacts.md#contactsoul-path-migration).
