# Architecture cleanup roadmap

The current milestone is making Marionette easier to maintain while preserving her local operation, data formats, model settings and launch commands. The [architecture guide](architecture.md) describes the implementation. [Ideas](ideas/README.md) remain discussion only.

## Completed work

| Phase | Result |
|---|---|
| 1 · Verification | One [offline command](setup.md#verification) checks the checkout using disposable profiles, servers and fixtures. |
| 2 · Imports and paths | Shared [paths](../src/marionette/paths.py) and [startup checks](../src/marionette/preflight.py) support direct launches from the checkout. |
| 3 · Packages | The [source map](architecture.md#reviewing-the-code) groups related code and keeps optional environments independent. |
| 4 · Conversations | [Routing](context.md#conversation-routing) separates scheduling, individual turns, commands and authorization. |
| 5 · Tools | One [registry](qwen-agent.md#tool-selection) controls per-turn tool selection and checks required foundational skills. |
| 6 · Components | Input, rendering, streaming, tool results, skills, navigation, storage and diagnostic queries have distinct owners. See the [request lifecycle](architecture.md#request-lifecycle). |
| 7 · Documentation and housekeeping | The [folder map](../README.md#folder-map), maintainer guide and [experiment index](experiments/README.md) separate current instructions from evidence. Startup writes [observations](setup-datasheet.md) under the private data directory by default. |

## Phase 8 · Integration verification

Planned. Use isolated synthetic profiles, a separate database and a recorded revision. Keep personal profiles, credentials, live conversations and raw diagnostics out of test results.

1. Run [offline verification](setup.md#verification). Confirm foundational skill reads, routing, reset boundaries, same-version backup restoration, no routine diagnostic payload writes and orderly recorder saving.
2. Launch the installed 9B model through the normal scripts. Verify the loaded model, device, template, token allowances and effective sampling against [setup](setup.md#runtime-decision). Check ordinary generation, cancellation and clean shutdown.
3. Exercise local tools, private skill changes, browsing and mixed tool use. Compare outcomes with the actual stored changes and source evidence. Identify which checks used fixtures or live services.
4. Switch synthetic contacts, exercise rollover and inspect database integrity after shutdown. Report loading, functional behavior, answer quality, performance and long-session reliability separately. Keep cross-database migration listed as unverified until tested.

## Phase 9 · Recovery checkpoint decision

After reviewing the integration results and unresolved risks, decide whether to create a new stable tag. Keep [baseline-v4](baseline.md) fixed. A candidate needs a specific commit, configuration, recovery instructions, verification record and explicit approval. A passing offline suite alone does not create a baseline.

## Issues to track separately

These are review priorities. Each behavior change needs its own decision and regression tests.

| Priority | Follow-up |
|---|---|
| Critical | Review [memory reset](reset-memory.md) deletion scope and unexpected fields that can survive in the owner profile. Verify unrelated files remain safe. |
| High | Check Discord replay across reset and reconnection, owner linking during first setup, stale contact-note snapshots in retained messages and multiple checkouts sharing one data directory. |
| Medium | Exercise [diagnostic evidence limits](log-queries.md#results-and-limits) on long tool sequences. Recheck callable-tool reporting and startup coverage as integrations change. Phases 2, 3 and 5 added [preflight](../tests/core/test_setup.py) and [selection](../tests/core/test_tool_selection.py) regressions. |

Changes to autonomy, memory-writing policy, tool execution limits or model behavior require a separate design decision.
