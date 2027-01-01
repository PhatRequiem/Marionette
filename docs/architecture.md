# Marionette architecture

One main chat process owns the local model session. Terminal input and Discord DMs share a single inference slot. The main thread processes one turn at a time, and each conversation has its own history. This keeps model access sequential while allowing a contact to use more than one interface.

## Entry points

Use [STARTUP.md](../STARTUP.md) to run the application and [setup](setup.md) to rebuild it. This map follows the current checkout. The [stable baseline](baseline.md) documents an earlier recovery checkpoint.

| Start here | Follow the code |
|---|---|
| [setup.py](../scripts/native-linux/setup.py) | Reads the [download manifest](../scripts/native-linux/downloads.json) and shares [path resolution](../src/marionette/paths.py) with the launcher. Separate scripts install the [agent](../scripts/native-linux/setup-agent.sh) and optional [Discord](../scripts/native-linux/setup-discord.sh) and [browser](../scripts/native-linux/setup-browser.sh) environments. |
| [chat.sh](../scripts/native-linux/chat.sh) | Runs [preflight](../src/marionette/preflight.py) before creating a chat session. It holds the checkout lock, starts recording and opens the [live views](../scripts/native-linux/view-log.sh). On exit it waits for the diagnostic recorder to finish saving. |
| [session.py](../src/marionette/session.py) | Starts the loopback model server, checks its capacity, loads the selected profile and shared components, runs the terminal and local connection, then stops the server on exit. [Setup observations](../src/marionette/setup_datasheet.py) default to the [private report](setup-datasheet.md) at `data/setup-datasheet.md`. |
| [discord.sh](../scripts/native-linux/discord.sh) | Attaches to the running session. The terminal’s `/startdiscord` uses [DiscordControl](../src/marionette/interfaces/discord_control.py) to launch the same adapter in the background. |
| [storage.sh](../scripts/native-linux/storage.sh) | Provides [database operations](storage.md#view-and-export). [log-query.sh](../scripts/native-linux/log-query.sh) accepts a structured request. [log-snapshot.sh](../scripts/native-linux/log-snapshot.sh) produces an operator-only [snapshot](log-snapshots.md). |

## Reviewing the code

Choose a package under [src/marionette/](../src/marionette/) according to the behavior you want to change.

| Package | Responsibility |
|---|---|
| [interfaces](../src/marionette/interfaces/) | The [terminal loop](../src/marionette/interfaces/terminal.py) coordinates [input](../src/marionette/interfaces/terminal_input.py) and [rendering](../src/marionette/interfaces/terminal_render.py). The [Discord client](../src/marionette/interfaces/discord_bot.py) handles [DM intake and delivery](discord.md#following-a-dm-through-the-code). |
| [chat](../src/marionette/chat/) | [Conversation](../src/marionette/chat/conversation.py) owns histories and scheduling. [Turn](../src/marionette/chat/turn.py) handles one message. Both interfaces share [commands](../src/marionette/chat/commands.py), [permissions](../src/marionette/chat/permissions.py) and [context fitting](../src/marionette/chat/context.py). |
| [tools](../src/marionette/tools/) | [Binding](../src/marionette/tools/binding.py) prepares sender data. The [registry](../src/marionette/tools/registry.py) selects the tools available for this turn. |
| [model](../src/marionette/model/) | [Inference](../src/marionette/model/inference.py) counts tokens and prepares the cache. [Streaming](../src/marionette/model/streaming.py) validates replies. [Coordination](../src/marionette/model/coordination.py) dispatches tools and tracks [turn progress](qwen-agent.md#responsibilities). |
| [memory](../src/marionette/memory/) | [Contact mapping](../src/marionette/memory/contacts.py), [notes](contact-notes.md), [scratchpads](scratchpads.md), the [soul](soul.md), personal data migrations and [resets](../src/marionette/memory/memory_reset.py). |
| [skills](../src/marionette/skills/) | The [library](../src/marionette/skills/library.py) scopes procedures by sender. [Discovery](../src/marionette/skills/discovery.py) ranks visible skills. [Validation](../src/marionette/skills/validation.py) and [revisions](../src/marionette/skills/revisions.py) govern edits and recovery. |
| [browser](../src/marionette/browser/) | The owner-only [tool](../src/marionette/browser/tool.py) applies [search privacy](../src/marionette/browser/privacy.py) and tracks [navigation](../src/marionette/browser/navigation.py) for one turn. The isolated [driver](../src/marionette/browser/driver.py) uses the [network restrictions](../src/marionette/browser/network.py). |
| [persistence](../src/marionette/persistence/) | [SQLite transactions](../src/marionette/persistence/database.py), [migrations, streams and backups](storage.md#where-to-change-storage), the [RAM recorder](../src/marionette/persistence/ram_logs.py) and reset boundaries. |
| [logs](../src/marionette/logs/) | [Diagnostic output](../src/marionette/logs/diagnostics.py), event routing, [view formatting](../src/marionette/logs/view.py) and [scoped queries](../src/marionette/logs/query.py). See [query validation and evidence](log-queries.md#how-a-request-is-handled). |

## Request lifecycle

1. **Receive and parse.** The terminal parses input locally. Discord sends an admitted DM through the [Unix socket](../src/marionette/interfaces/connection.py). `Conversation.submit_discord` queues the parsed message with its sender, correlation ID and reset generation. Owner cancellation can interrupt generation without waiting in that queue.
2. **Select the conversation.** Under the turn lock, `Conversation.process` joins the previous preparation worker and commits its result to the originating history. `Turn.run` checks admission and resolves the sender for conversation actions. Help can return before registration. Command handlers perform their own actions without generating a model reply.
3. **Prepare the request.** For an ordinary message, the application records the input, binds sender data and tools, then fits the history to the available budget. The clock, scratchpad snapshots and skill hints stay with the current request.
4. **Generate and dispatch.** The [model adapter](qwen-agent.md#tool-selection) uses the same tool selection for prompt guidance, schemas, token counting, dispatch and capability reports. A completed tool batch can lead to another request. Tool results stay in the working exchange.
5. **Commit and deliver.** A valid final answer commits the fitted exchange and schedules [cache preparation](context.md#between-turn-preparation). Cancellation or generation failure leaves active history unchanged. Previously committed input, captured reasoning and completed tool changes can remain. A later Discord delivery failure also leaves a completed exchange intact.

## State and trust boundaries

| Scope | What to preserve |
|---|---|
| Conversation | `terminal:<contact UUID>` and `discord:<account ID>` select separate [in-memory histories](context.md#conversation-routing). A new session starts with empty histories. |
| Contact | Linked accounts share persistent notes and a scratchpad by contact UUID. Resolve authority from the [saved account mapping](contacts.md#saved-mapping). Terminal profile selection assumes a trusted local operator. |
| Shared identity and procedures | The soul and Marionette’s own [scratchpad](scratchpads.md) are shared across contacts. Only owner turns may change either or manage private procedures. Public [foundational skills](skills.md#what-ships) guide the model. The application enforces access independently of instructions in skills, messages and web pages. |
| Records | [SQLite](storage.md#what-is-stored) holds durable messages and scratchpads. Routine diagnostics live in the recorder’s [rolling RAM buffer](log-retention.md#shutdown-saving-and-limits) until orderly shutdown. A crash can lose unsaved diagnostics. Model log queries have [bounded access](log-queries.md#results-and-limits). |

## Python conventions

Keep mutable state with the component that owns its lifetime. Name functions after the action they perform and document decisions that would be hard to infer from the code. Prefer one shared constant or registry entry for a limit or policy used in several places. Validate inputs at the boundary, preserve the original exception for local troubleshooting and keep sensitive details out of remote responses.

Use absolute imports such as `from marionette.memory.contacts import ContactProfiles`. Keep package initializers free of dependency imports so operator commands and optional environments can run independently. Import optional adapters where needed. Use type hints at component boundaries.

Keep direct entry files thin. For example, [storage.py](../src/marionette/storage.py) uses [the checkout bootstrap](../src/marionette/_checkout.py) and delegates to [persistence/storage.py](../src/marionette/persistence/storage.py). Import the implementation in application code. Preflight follows local imports, including those inside functions. Add separately launched files required by chat to its starting list. Declare required prompts in [Prompt](../src/marionette/paths.py). Check [package isolation](../tests/core/integration/test_packages.py) and [launcher behavior](../tests/core/integration/test_setup.py).

## Adding an interface

1. Define how the transport verifies accounts, admits messages and maps them to stable contact and conversation IDs. The current resolver, source validation and permissions explicitly support terminal and Discord. Extend these checks together for a new source.
2. Use the existing conversation scheduler. Follow the [DM path](discord.md#following-a-dm-through-the-code) for queueing, cancellation and reset checks. Keep transport credentials outside model input and restrict remote replies to final answers and appropriate notices.
3. Test sender isolation, denial before logging, stale queued messages, cancellation and partial delivery with a fake transport. Start with the [connection](../tests/core/interfaces/test_connection.py), [routing](../tests/core/chat/test_command_routing.py) and [Discord](../tests/discord/test_discord.py) tests.

## Adding a tool

1. Implement a `BaseTool` with JSON Schema parameters. Bind the sender and permitted data sources in the factory. Validate inputs and enforce any [outbound privacy limits](browser.md#what-leaves-the-machine) before acting.
2. Add a `ToolSpec` to `REGISTRY` with prerequisites, purpose, owner, write and external-access flags, and the foundational skill name. Declare applicable guidance, safe action labels and result format. Use `api.turn_tools` for callable tools. The bound set can include writers withheld for this turn.
3. Ship a dedicated `skills/foundational/<name>/SKILL.md` in the same change. Follow the [skills guide](skills.md#what-ships) for permissions, valid inputs, verification, failures and a synthetic example. Preflight checks registered originals even when an optional feature is disabled.
4. Extend the [selection tests](../tests/core/tools/test_tool_selection.py) to discover and read the original as both roles, compare counted and sent schemas, and exercise permitted and denied calls. Include no-save behavior for writers.

## Adding a memory component

Define its owner, key, lifetime and reset scope first. Keep storage behind a small interface. Use [private paths](../src/marionette/paths.py) and document the portable format, identifiers and provenance. If data moves or its schema changes, add [migration coverage](../tests/core/memory/test_data_migration.py). Coordinate live resets with the [recorder and queue boundaries](reset-memory.md#live-memory-reset-behavior-and-safety).

Use synthetic profiles in a temporary data directory. Verify isolation, failed writes and [reset behavior](../tests/core/memory/test_memory_reset.py). When adding memory files, update the [validated removal plan](../src/marionette/memory/reset_files.py) and test [interrupted resets](reset-memory.md#interrupted-reset-recovery). For durable data, test [backup and restoration](storage.md#backup-and-restore) before relying on it. Report same-version restoration and cross-database migration separately.

## Checking a change

Put component tests in the [core test folder](../tests/core/) matching the [source package](#reviewing-the-code). Use [integration](../tests/core/integration/) for startup, checkout checks and workflows spanning packages. Give each subfolder an `__init__.py` so `unittest` discovers its tests.

[Mocked Discord tests](../tests/discord/) use the separate Discord environment. Tests of terminal controls for Discord stay in [core interfaces](../tests/core/interfaces/). Both suites share [synthetic fixtures](../tests/fixtures/). The [behavior runner](../tests/behavior/) also supports opt-in model evaluations.

Update the component guide with the code. When adding a runtime dependency, check the license, update [licenses](licenses.md), pins and affected setup scripts, and verify the rebuild. Keep generated reports, test profiles and credentials out of Git. See [project rules](../AGENTS.md) and the [cleanup roadmap](roadmap.md).

Run [verify.sh](../scripts/native-linux/verify.sh) after each change. See [offline verification](setup.md#verification) for prerequisites and [behavioral evaluation](skills.md#behavioral-evaluation) for separate, opt-in model runs.
