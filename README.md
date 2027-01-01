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

Terminal profiles and linked accounts use permanent contact UUIDs. The schema-2 registry also stores preferred names, timezones, and creation/update timestamps; see [identities and migration](docs/contacts.md). The current architecture is captured in `baseline-v4`; the previous [V3 guide](docs/archive/baseline-v3-2026-11-09.md) is archived and its tag stays unchanged. Each Discord DM and the terminal have separate histories. Linked accounts share the contact’s notes, not their message history. The main terminal displays messages and answers from both sources.

## Reviewing the code

Start with these files, in order:

| File | Responsibility |
|---|---|
| [chat.sh](scripts/native-linux/chat.sh) | Launch options, private session files, recorder, and three log windows |
| [paths.py](src/marionette/paths.py) and [preflight.py](src/marionette/preflight.py) | Resolve checkout and library paths, then check chat dependencies and prompts before startup |
| [session.py](src/marionette/session.py) | Component startup, server lifetime, readiness, and shutdown |
| [terminal.py](src/marionette/terminal.py) | Profile selector, typed input, colors, and display of terminal/Discord exchanges |
| [conversation.py](src/marionette/conversation.py) | Separate histories, sequential turns, identity resolution, and permission checks |
| [turn_clock.py](src/marionette/turn_clock.py) | Per-turn UTC, sender and city times from system timezone data |
| [context.py](src/marionette/context.py) | Exact history fitting and between-turn rollover preparation |
| [inference.py](src/marionette/inference.py) | Local HTTP, exact budgets, cache preparation, and Qwen-Agent response adapter |
| [task_progress.py](src/marionette/task_progress.py) | Turn-local research topics and evidence checks |
| [coordination.py](src/marionette/coordination.py) | Qwen-Agent tool loop with explicit tool registration |
| [skills.py](src/marionette/skills.py) and [skill_tools.py](src/marionette/skill_tools.py) | Foundational procedures, private revisions and sender-scoped skill tools |
| [contact_notes.py](src/marionette/contact_notes.py) | Bounded Markdown contact notes and current-contact add/patch/remove tool |
| [soul.py](src/marionette/soul.py) | Permanent self UUID, revisioned soul, and self-editing tool |
| [memory_reset.py](src/marionette/memory_reset.py) and [reset_boundary.py](src/marionette/reset_boundary.py) | Owner-only live memory reset and recorder boundaries |
| [data_migration.py](src/marionette/data_migration.py) | Preserving legacy contact and soul paths during startup |
| [scratchpads.py](src/marionette/scratchpads.py) | Per-contact working notes in RAM and model tools to read and edit them |
| [contacts.py](src/marionette/contacts.py) | Saved profiles, linked accounts, and sender metadata |
| [commands.py](src/marionette/commands.py) | Command recognition and conversation-scoped actions |
| [permissions.py](src/marionette/permissions.py) | Restrict clearing to the sender’s own conversation |
| [connection.py](src/marionette/connection.py) | Private local connection to the conversation manager |
| [discord.sh](scripts/native-linux/discord.sh) | Attach Discord to the running chat and display its connection log |
| [discord_bot.py](src/marionette/discord_bot.py) | Optional human one-to-one DM transport, sequential delivery, and local transcript |
| [style.py](src/marionette/style.py) and [log_view.py](src/marionette/log_view.py) | Shared colors and human-readable log views |
| [storage.py](src/marionette/storage.py) and [storage.sh](scripts/native-linux/storage.sh) | SQLite messages/events, live views, portable export, and verified backups |
| [diagnostics.py](src/marionette/diagnostics.py) | Shared synchronized writer for client and runtime diagnostics |
| [ram_logs.py](src/marionette/ram_logs.py) | Existing-recorder RAM buffer, live views, and shutdown saving |
| [retention.py](src/marionette/retention.py) | [Rolling diagnostic batches and protected error windows](docs/log-retention.md) |
| [log_router.py](src/marionette/log_router.py) | Diagnostic classification and reversible human-readable formatting |
| [discord_control.py](src/marionette/discord_control.py) and [discord_access.py](src/marionette/discord_access.py) | Background Discord and DM rules |
| [log-query.sh](scripts/native-linux/log-query.sh) and [log_tool.py](src/marionette/log_tool.py) | Operator and model access to structured diagnostics |
| [log_snapshot.py](src/marionette/log_snapshot.py) | Standalone [on-demand message diagnostics](docs/log-snapshots.md); not connected to the model |
| [view-log.sh](scripts/native-linux/view-log.sh) | Follow a saved log until the chat ends |
| [setup.py](scripts/native-linux/setup.py) and [downloads.json](scripts/native-linux/downloads.json) | Install and verify the pinned runtime and model |
| [setup-agent.sh](scripts/native-linux/setup-agent.sh) | Install pinned Qwen-Agent dependencies for main chat |
| [setup-discord.sh](scripts/native-linux/setup-discord.sh) | Install pinned Discord dependencies and create the local credential template if missing |
| [verify.sh](scripts/native-linux/verify.sh) | Run the [offline verification suite](docs/setup.md#verification) |
| [tests/core](tests/core) | Core regression checks using synthetic data; no personal conversations or model downloads |
| [tests/discord](tests/discord) | Optional Discord transport checks using mocked delivery |

`session.py` connects the components. `terminal.py` renders streamed text through a per-reply callback; inference and conversation code do not import terminal UI code. Future interfaces can supply their own callback while reusing identity, permissions, and conversation handling. The current Discord connection still queues work for the main terminal thread, preserving sequential generation across separate conversations. For diagnostic flow and test commands, see [operation and verification](docs/setup.md).

## Folder map

- `STARTUP.md`: step-by-step launch and stop guide, with optional features clearly marked.
- `prompts/` contains guidance for [identity and contact notes](prompts/identity.md), skills and diagnostic tools.
- `src/marionette/`: application code—terminal chat, optional Discord DMs, rollover, and diagnostic log processing.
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
- `tests/discord/`: optional Discord transport tests—human one-to-one DM filtering, delivery, attachment to main chat, and reasoning isolation.
- `~/AI Infrastructure/AI Local Models/`: shared local model library outside the checkout; [setup and launch](docs/setup.md#shared-model-storage) use `Qwen/Qwen3.5/9B/Uncensored/HauhauCS-Aggressive/<revision>/`.
- `data/downloads/`: verified runtime archive; ignored by Git.
- `visual design/`: local visual references, independent of terminal chat; currently untracked.
- `tests/behavior/` contains [synthetic skill evaluations](docs/skills.md#behavioral-evaluation), including opt-in local model runs.
- `tests/fixtures/` provides disposable checkouts, a local fake server, and scripted tool and browser responses.
- `tests/core/`: core application tests—setup, chat, shared connection, rollover, logging, and lifecycle.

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
