# Marionette

Local terminal chat with HauhauCS Qwen3.5-9B Uncensored Aggressive using a small Python terminal client and llama.cpp’s `llama-server`. Runs in the foreground with a local HTTP server owned by the client, no persistent background service or required account. Each launch opens three live terminals (connections/requests, model processing and reasoning) and saves conversations in local SQLite. Diagnostics use a [500 MB RAM rolling buffer](docs/log-retention.md), saved on shutdown. Saved conversations are not automatically reloaded as memory.

## Quick start

Follow [STARTUP.md](STARTUP.md) to launch her in the terminal and optionally connect Discord. It lists the steps in order and explains how to stop each part.

Marionette has [16 foundational skills and seven advisory protocols in V1.5](docs/skills.md). She can create, revise and restore private procedures in owner conversations. Owner-only [reset commands](docs/reset-memory.md) work in terminal and Discord without reloading the model. `/resetmemory` keeps skills, `/resetskills` keeps memory, and `/resetall` clears both while retaining the originals.

For a new installation, see [local setup](docs/setup.md). Setup downloads and verifies the pinned runtime and model. Terminal chat works offline.

Optional [Chromium browser](docs/browser.md) gives the owner live public web research through Selenium. She can switch between web research, skills and local tools in the same turn.

Optional phone access: [Discord DM setup](docs/discord.md). Launch her first, then optionally use `/startdiscord` as the terminal owner or attach Discord in a fifth terminal. It accepts human one-to-one DMs, sends only final answers to Discord, and displays messages and answers in main chat with reasoning and tool summaries in the separate Reasoning window. Discord requires an account and internet access.

## Status and architecture

The current base runs HauhauCS Qwen3.5-9B Uncensored Aggressive Q4_K_M on the RX 7900 XT with Vulkan, a 65,536-token context, and thinking enabled (white reasoning, pink answers). Qwen-Agent coordinates model/tool turns, including bounded [contact notes](docs/contact-notes.md) that are supplied automatically and can be updated proactively. Each contact also has a [temporary scratchpad](docs/scratchpads.md) that follows them between linked accounts. Our client still owns exact context trimming and background cache preparation. See [tool coordination](docs/qwen-agent.md). Her [editable soul](docs/soul.md) starts blank and supplies system context only once filled. The model can query the automatic [setup datasheet](docs/setup-datasheet.md), live status and [bounded diagnostics](docs/log-queries.md). Its loopback server stops when chat exits.

The [9B model configuration and verification](docs/setup.md#runtime-decision) use the existing shared GGUF. The saved V4 tag still selects the original 4B model.

The **last saved stable baseline** is **`baseline-v4` (2026-11-11)**: a deliberately saved, simple working foundation to return to if later development becomes cluttered or unreliable. It records the program at that checkpoint, not the current setup. Later changes are not automatically included; a new baseline requires a deliberate decision and a new tag. Recovery steps are in [the baseline guide](docs/baseline.md).

See [context policy and verified behavior](docs/context.md) for allowances, trimming, cache preparation, and limitations. See the [last saved stable baseline and its verification](docs/baseline.md) and [log guide](docs/logs.md). See [SQLite storage, export, and recovery](docs/storage.md). Historical experiments live under `docs/experiments/`.

Terminal profiles and linked accounts use permanent contact UUIDs. The schema-2 registry also stores preferred names, timezones and creation/update timestamps. See [identities and migration](docs/contacts.md). Each Discord DM and the terminal have separate histories. Linked accounts share the contact’s notes. The main terminal displays both sources. The [V3 guide](docs/archive/baseline-v3-2026-11-09.md) remains archived alongside earlier checkpoints.

## Reviewing the code

Start at [chat.sh](scripts/native-linux/chat.sh). It runs [startup checks](src/marionette/preflight.py), starts the recorder and opens three live views. [session.py](src/marionette/session.py) starts the local server, connects the components and handles shutdown. The [source layout guide](docs/setup.md#source-layout) explains imports and command entry points.

| Package under `src/marionette/` | Responsibility |
|---|---|
| [interfaces](src/marionette/interfaces/) | The [terminal loop](src/marionette/interfaces/terminal.py) coordinates [input](src/marionette/interfaces/terminal_input.py) and [rendering](src/marionette/interfaces/terminal_render.py). The [Discord bot](src/marionette/interfaces/discord_bot.py) queues DMs through the [local connection](src/marionette/interfaces/connection.py). See [DM handling and delivery](docs/discord.md#following-a-dm-through-the-code). |
| [chat](src/marionette/chat/) | [Conversation](src/marionette/chat/conversation.py) keeps histories separate and runs one [turn](src/marionette/chat/turn.py) at a time. Both interfaces share [commands](src/marionette/chat/commands.py), [permissions](src/marionette/chat/permissions.py) and [context budgets](src/marionette/chat/context.py). See [conversation routing](docs/context.md#conversation-routing). |
| [model](src/marionette/model/) | [Inference](src/marionette/model/inference.py) handles exact token counts, cache preparation and [streaming](src/marionette/model/streaming.py). The [coordinator](src/marionette/model/coordination.py) runs the tool loop. See [prompts, tool results and progress](docs/qwen-agent.md#responsibilities). |
| [tools](src/marionette/tools/) | [Binding](src/marionette/tools/binding.py) prepares sender-specific context. The [registry](src/marionette/tools/registry.py) selects the tools used for prompts, token counts, execution and [capability reports](docs/qwen-agent.md#tool-selection). |
| [memory](src/marionette/memory/) | [Contacts](src/marionette/memory/contacts.py), notes, scratchpads, the soul, migrations and [owner resets](src/marionette/memory/memory_reset.py). |
| [skills](src/marionette/skills/) | The [library](src/marionette/skills/library.py) scopes procedures to the sender. [Discovery](src/marionette/skills/discovery.py) ranks visible skills. [Validation](src/marionette/skills/validation.py) and [revisions](src/marionette/skills/revisions.py) govern edits and recovery. |
| [browser](src/marionette/browser/) | The owner-only [tool](src/marionette/browser/tool.py) applies [search privacy](src/marionette/browser/privacy.py) and tracks [navigation](src/marionette/browser/navigation.py) for one turn. The [Chromium driver](src/marionette/browser/driver.py) enforces [network restrictions](src/marionette/browser/network.py). |
| [persistence](src/marionette/persistence/) | [SQLite](src/marionette/persistence/database.py) saves conversations. The [RAM recorder](src/marionette/persistence/ram_logs.py) keeps diagnostics until orderly shutdown under the [retention policy](docs/log-retention.md). See [migrations, streams and backups](docs/storage.md#where-to-change-storage). |
| [logs](src/marionette/logs/) | [Diagnostic output](src/marionette/logs/diagnostics.py), routing, [live views](src/marionette/logs/view.py), [scoped queries](src/marionette/logs/query.py) and [operator-only snapshots](docs/log-snapshots.md). See [request validation and evidence](docs/log-queries.md#how-a-request-is-handled). |

| Native Linux scripts | Purpose |
|---|---|
| [setup.py](scripts/native-linux/setup.py), [downloads.json](scripts/native-linux/downloads.json), [setup-agent.sh](scripts/native-linux/setup-agent.sh) | Verify the pinned runtime and model and install the chat environment. |
| [setup-browser.sh](scripts/native-linux/setup-browser.sh), [setup-discord.sh](scripts/native-linux/setup-discord.sh), [discord.sh](scripts/native-linux/discord.sh) | Install optional environments and attach Discord to chat. |
| [storage.sh](scripts/native-linux/storage.sh), [view-log.sh](scripts/native-linux/view-log.sh), [log-query.sh](scripts/native-linux/log-query.sh), [log-snapshot.sh](scripts/native-linux/log-snapshot.sh) | Manage saved data, follow live views and inspect diagnostics. |
| [verify.sh](scripts/native-linux/verify.sh) | Run the [offline verification suite](docs/setup.md#verification). |

## Folder map

- `STARTUP.md`: step-by-step launch and stop guide, with optional features clearly marked.
- `prompts/` contains guidance for [identity and contact notes](prompts/identity.md), skills and diagnostic tools.
- [src/marionette/](src/marionette/) holds startup code, command entry points and the [application packages](#reviewing-the-code).
- `scripts/native-linux/`: installation, terminal/Discord launchers, log-window launcher, and pinned dependency manifests.
- `docs/`: setup requirements, operation, and decisions.
- `docs/ideas/`: [discussion-only ideas](docs/ideas/README.md), separate from approved work and current behavior.
- `data/browser/` — temporary Chromium sessions, ignored by Git.
- `runtime/browser/` — isolated Selenium environment, ignored by Git.
- `docs/licenses.md`: active dependency versions and licenses.
- `~/AI Infrastructure/AI Apps/Inference Engines/Language Models/llama.cpp/`: shared versioned inference runtime and bundled licenses; outside Git. See [runtime storage](docs/setup.md#shared-inference-runtime).
- `data/conversations/`: SQLite conversation/event database, optional private exports and backups; ignored by Git.
- `data/contacts/`: private, portable JSON profile registry; ignored by Git.
- `data/contact_notes/`: private Markdown contact notes, one file per contact UUID; ignored by Git.
- `skills/foundational/` — original Markdown procedures shipped with the checkout.
- `data/skills/` — private learned procedures, overrides and revisions, ignored by Git.
- `data/soul/`: private self identity and soul revision history; ignored by Git.
- `data/session/`: private socket and current logging-session descriptor; ignored by Git.
- `data/discord/`: private bot credentials and connection/setup locks; ignored by Git.
- `runtime/agent/`: project-specific, hash-locked Qwen-Agent environment; ignored by Git.
- `runtime/discord/`: isolated optional Discord Python environment; ignored by Git.
- [tests/discord/](tests/discord/) checks DM filtering, delivery, attachment to main chat and reasoning isolation with mocked delivery.
- `~/AI Infrastructure/AI Local Models/`: shared local model library outside the checkout; [setup and launch](docs/setup.md#shared-model-storage) use `Qwen/Qwen3.5/9B/Uncensored/HauhauCS-Aggressive/<revision>/`.
- `data/downloads/`: verified runtime archive; ignored by Git.
- `visual design/`: local visual references, independent of terminal chat; currently untracked.
- `tests/behavior/` contains [synthetic skill evaluations](docs/skills.md#behavioral-evaluation), including opt-in local model runs.
- `tests/fixtures/` provides disposable checkouts, a local fake server, and scripted tool and browser responses.
- [tests/core/](tests/core/) checks setup, chat, shared connections, rollover, logging and lifecycle with synthetic data.

See [native Linux setup and operation](docs/setup.md) and [licenses](docs/licenses.md).

## Archives

Keep inactive material separate from current files:

| Folder | Contents |
|---|---|
| `data/conversations/archive/` | Optional manually retained private exports or backups |
| `docs/archive/` | Retired guides; current guides remain directly under `docs/` |
| `visual design/archive/` | Superseded visual references |

Archiving documents and private exports is manual. Routine diagnostic events expire automatically under the [rolling retention policy](docs/log-retention.md). For the current SQLite database, use the [backup procedure](docs/storage.md#backup-and-restore); do not move a live database or separate its WAL/SHM sidecars. Archives under `data/` remain private and ignored by Git. Visual references, including their archive, remain local and untracked. These local folders can be created when needed on a new checkout. Unused model variants such as BF16 stay alongside Q4 in the shared model library; the download manifest selects Q4 for Marionette.

Use Git history for retired source, scripts, and tests; do not keep duplicate old code in the active tree. Experiment reports stay under `docs/experiments/`. Runtime versions already have versioned directories; keep the manifest-selected runtime in place. Archives on the same disk are not backups.
