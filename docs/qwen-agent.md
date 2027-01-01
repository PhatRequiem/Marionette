# Qwen-Agent tool coordination

Marionette uses pinned **Qwen-Agent 0.0.34** for model streaming and explicit tool dispatch. The production tools are `update_contact_notes` for the current sender’s [notes](contact-notes.md), owner-only `update_soul` for [Marionette’s soul](soul.md), `read_scratchpads` and `update_scratchpad` for [temporary working notes](scratchpads.md), `query_logs` for [bounded diagnostics](log-queries.md), and `list_skills`, `read_skill` and owner-only `manage_skill` for [procedures](skills.md). The optional owner-only [browser](browser.md) uses Selenium. The same authorized tool schemas stay available after browsing. There is no shell access or automatic tool discovery.

## Responsibilities

- [Tool binding](../src/marionette/tools/binding.py) prepares the selected sender’s data after the previous preparation worker finishes. [Permissions](../src/marionette/chat/permissions.py) recheck the saved account mapping for owner actions. The [registry](../src/marionette/tools/registry.py) determines which tools are callable.
- The [coordinator](../src/marionette/model/coordination.py) runs the model and dispatches complete tool batches. It accepts only explicit `BaseTool` objects with JSON Schema parameters. Using Qwen-Agent’s public `Agent` initializer avoids the file memory, document parser and retrieval components in `FnCallAgent`.
- [Result interpretation](../src/marionette/model/tool_results.py) supplies action labels, outcomes and write feedback. [Turn progress](../src/marionette/model/turn_progress.py) owns the evidence retained during compaction, repeated-write checks and progress reports for one reply.
- The [inference adapter](../src/marionette/model/inference.py) counts tokens and prepares the cache. [Prompt construction](../src/marionette/model/prompts.py) combines sender guidance, the skill index and the applicable tool instructions. Counting and generation share the thinking setting and conversion of legacy tool result IDs to `tool_call_id`.
- The [local HTTP clients](../src/marionette/model/transport.py) ignore inherited proxies. Automatic SDK retries are disabled. The SDK parses the stream and Qwen-Agent assembles messages. [Reply streaming](../src/marionette/model/streaming.py) checks each request’s budget and completion status, records usage and rejects truncated calls before dispatch.
- `conversation.py` and `context.py` maintain separate conversation histories, exact token fitting, whole-exchange removal, and background cache preparation after replies. Qwen-Agent trimming is disabled with `max_input_tokens=0`. Launch commands, shared terminal/Discord identity, colors, logs, model, context capacity, and sampling configuration remain unchanged.

## Tool selection

Each entry in `REGISTRY` names a factory, prerequisites, access level, write and external access, a foundational skill and a purpose. A tool can also declare system guidance, safe action labels and its result format. The application creates new instances for the current sender in registry order. Browser availability requires owner access and an enabled local browser installation. Log queries require a session and a file-backed conversation database.

One selection covers the model request and all its follow-ups. `api.tools` exposes the bound instances for internal inspection. Use `api.turn_tools` for callable tools. A recognized no-save request excludes every writer. A request to copy another contact’s private information excludes the contact-note writer. Both restrictions expire on the next binding. Public skill descriptions can mention tools that the sender cannot call.

The effective selection supplies system guidance, schemas, exact token counts, dispatch, the diagnostic list of callable tools and [status reports](log-queries.md#results-and-limits). The adapter checks that the outgoing schemas match the selection before sending a tool request. Startup, reset and `/context` use the same selection process without creating a note or requesting a reply. The browser discards private comparisons and page state on completion, cancellation or failure.

When adding a tool, register its factory and policy in one entry, ship its [foundational skill](skills.md#what-ships) and extend the [selection tests](../tests/core/test_tool_selection.py). Test both allowed and denied calls. A new write tool must also pass the no-save checks.

### Turn clock

At the start of each terminal or Discord model turn, [turn_clock.py](../src/marionette/chat/turn_clock.py) samples the host clock once. All requests for that turn share the UTC instant and the sender’s local time from the profile’s IANA zone. With no valid zone, the computer’s local time is labeled as host time and the sender’s zone stays unknown. The clock travels with the current message, keeping changing seconds out of the cached system prefix.

Current-time questions can include up to eight matched IANA zones or city names. World-clock and New Year questions also get a fixed sample of 14 zones across the date line. Python’s zoneinfo applies local offsets and daylight saving rules. These examples cover the current instant only. City names can be ambiguous and the sample cannot establish global proportions. Startup timestamps describe server launch. No external time service or extra tool is involved.

## Tool-turn behavior and boundaries

The coordinator uses the [seven advisory protocols](skills.md) throughout a turn. There is no fixed number of model requests or tool calls. The model may answer directly, keep working or explain a blocker. Neither message category nor a streak of failed lookups forces an answer. Stalls can continue indefinitely and hold the shared turn lock. The owner can use `/cancel` to interrupt generation. Cancellation, failure and shutdown do not undo completed actions.

Repeated results, empty skill searches, failures and unchanged writes prompt reassessment. Repeated scratchpad edits include a reminder to check whether the available evidence already answers the question, even when each edit changes the text. Consecutive successful scratchpad-only batches return a complete snapshot of all three pads. The working prompt keeps the latest of these snapshots so stale plans do not crowd out the task. Earlier writes remain in the diagnostic stream. Failed or mixed batches stay separate. The coordinator compares the latest 128 result signatures and tracks confirmed changes. An exact replay of the last applied write to the same target returns an explanation without reapplying it. Write results include `write_outcome` and a reporting hint. Only `changed` confirms a change. Recheck uncertain outcomes before retrying.

[Task progress](../src/marionette/model/task_progress.py) records possible matches for up to six short English research subjects, later changes to scratchpad focus, and local tool outcomes. A search lead or a match on a single shared title word gives little evidence. For “character from work” the character must appear for a suggested match. A proposed visit is only a hint. Ambiguous names, paraphrases, other languages and long requests can defeat this heuristic. The model decides which claims are verified and when to answer.

The newest tool result carries `task_progress` during browsing or repeated scratchpad edits. Observations never replace the original request, enable tools or enter system instructions. If the prompt is tight, the coordinator can omit this report before condensing old exchanges. The [browser history](browser.md) remains available independently.

Registered tool schemas and reminders count toward the [per-request context](context.md). When a continuation is too large, the coordinator removes old history pairs from its working copy, then condenses whole earlier tool exchanges. A tool result carries confirmed write counts and up to eight short, untrusted excerpts. It drops excerpts or shortens oversized results in the latest batch if necessary. Missing details may require a fresh lookup. If the objective and minimum exchange cannot fit, the turn fails explicitly.

Tools stay bound to the sender. Recognized no-save requests exclude memory writes. Contact isolation, owner permissions and [browser network and privacy checks](browser.md) still apply. Unknown tools, interrupted or truncated tool requests and cancellation prevent dispatch. Greetings and capability questions use the same model settings and authorized tools as other messages.

Reasoning stays in local display and diagnostics. Tool turns buffer final text, discard a stray closed reasoning prefix and reject ambiguous markers, empty answers and leading unexecuted tool tags. Only the user message and final answer enter active history. Failed turns leave that history unchanged.

Model-request and tool-call start/end markers, each tool-loop prompt budget, model usage, and completed reasoning use the existing diagnostic stream. [Per-message request/tool IDs](logs.md#model-requests-and-tool-calls-within-a-message) link each call and its outcome; tool identity records also preserve the protocol call ID. A tool ending with `returned` can contain an error result and does not certify domain success. No extra log files are created. No tools are sent to Discord; it continues to receive final answers and existing status/error notices.

## Setup and upgrades

For an existing checkout run `./scripts/native-linux/setup-agent.sh`. Complete installation through `python scripts/native-linux/setup.py` also invokes it after verifying the existing shared model and inference engine. The launcher runs main chat with `runtime/agent/bin/python`; viewers keep system Python and Discord keeps its own environment.

The hash-locked `scripts/native-linux/agent-requirements.txt` pins the core framework and dependencies. No optional GUI, RAG, code-interpreter, or MCP extras are installed. Upstream's 0.0.34 minimal metadata omits NumPy, SoundFile, tqdm, and python-dateutil despite startup imports, so they are explicit requirements. Their installation does not enable those capabilities. See [licenses](licenses.md).

To deliberately upgrade, edit `agent-requirements.in`, regenerate with `uv pip compile --python python --generate-hashes scripts/native-linux/agent-requirements.in -o scripts/native-linux/agent-requirements.txt`, rerun setup, and retest the adapter, tool-result schema, inherited loop, native budgets, and background preparation. Current verification uses Python 3.14.10 on x86_64 Linux.

## Coordination verification — 2026-11-10 (before contact notes)

52 core and 11 mocked Discord checks pass. The suites cover normal streaming, reasoning separation, unchanged background preparation, command permissions, identities, launcher lifecycle, and shared-library paths. A synthetic tool test drives the real Qwen-Agent loop through HTTP-boundary mocks, verifies tool-result delivery to a second model request, and confirms only the final answer is retained. Unknown tools, incomplete/truncated calls, and oversized follow-up prompts are rejected. Synthetic tools exist only in tests, not in the live launcher.

Full setup verified and reused the existing shared runtime/model and all 68 locked Python packages. A normal 65,536-context GPU session displayed reasoning, answered `2 plus 2 equals 4.`, recorded 124 prompt/841 completion tokens, and shut down cleanly. A separate 8,192-context run exposed only the synthetic test tool: the real Qwen model called it with `coordination-test`, received its result, and gave a final answer. The server stopped cleanly. No personal histories, live Discord DMs, or production tools were used. Background preparation is covered by regression tests; forced GPU rollover was not rerun for this change. This is functional verification, not a claim of improved model quality or long-session reliability. Baseline V3 remains a fixed historical recovery checkpoint.

For current contact-notes tool verification, see [contact notes](contact-notes.md).

Official references: [Qwen-Agent](https://github.com/QwenLM/Qwen-Agent), [function-call agent](https://github.com/QwenLM/Qwen-Agent/blob/main/qwen_agent/agents/fncall_agent.py), [Qwen3.5 native API example](https://github.com/QwenLM/Qwen-Agent/blob/main/examples/assistant_qwen3.5.py).
