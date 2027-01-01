# Marionette

Marionette is a local chat application for Linux. Terminal chat works offline after setup, without an account. Optional [Discord DMs](docs/discord.md) and [owner web research](docs/browser.md) use external services.

The current checkout runs **HauhauCS Qwen3.5-9B Uncensored Aggressive Q4_K_M** through llama.cpp with Vulkan, thinking enabled and a 65,536-token context. The last saved recovery tag, [baseline-v4](docs/baseline.md), uses the earlier 4B model. See [runtime choices](docs/setup.md#runtime-decision) and the [roadmap](docs/roadmap.md).

## Quick start

On a new machine, check the [Linux requirements](docs/setup.md#requirements-and-repeatable-installation) and run `python scripts/native-linux/setup.py` from the checkout. To launch an installed copy, run the following command.

```bash
./scripts/native-linux/chat.sh
```

Select a terminal profile and wait for **Ready**. Use `/help` for commands and `/exit` to stop. [STARTUP.md](STARTUP.md) covers optional connections, everyday use and orderly shutdown.

## Reviewing the code

[chat.sh](scripts/native-linux/chat.sh) starts recording and launches [session.py](src/marionette/session.py), which owns the local server. Terminal and Discord share one model slot. Each conversation has a separate active history that starts fresh on restart. Linked accounts share contact notes and a scratchpad. SQLite keeps saved messages, each contact’s scratchpad and Marionette’s own [shared scratchpad](docs/scratchpads.md).

Use the [architecture guide](docs/architecture.md) to [locate a module](docs/architecture.md#reviewing-the-code), [trace a request](docs/architecture.md#request-lifecycle) or extend the application. Run `./scripts/native-linux/verify.sh` for [offline verification](docs/setup.md#verification).

## Folder map

| Location | What belongs here |
|---|---|
| [src/marionette/](src/marionette/) | Application packages and command entry points |
| [scripts/native-linux/](scripts/native-linux/) | Setup, launch and maintenance scripts, pinned downloads and dependency locks |
| [prompts/](prompts/) and [skills/foundational/](skills/foundational/) | Model guidance and original procedures |
| [tests/](tests/) | [Component and integration tests](docs/architecture.md#checking-a-change), mocked Discord, shared fixtures and [behavioral evaluations](docs/skills.md#behavioral-evaluation) |
| [docs/](docs/README.md) | Guides by task, decisions and [licenses](docs/licenses.md) |
| `data/` | Private profiles, notes, skills, conversations, session files, credentials and [setup observations](docs/setup-datasheet.md) |
| `runtime/` | Isolated agent, browser and Discord environments |
| `~/AI Infrastructure/` | Shared [model files](docs/setup.md#shared-model-storage) and [inference engines](docs/setup.md#shared-inference-runtime) outside the checkout |

## Guides

- **Conversation** — [Profiles](docs/contacts.md), [context and rollover](docs/context.md), [tool selection](docs/qwen-agent.md) and [skills](docs/skills.md).
- **Memory** — [Contact notes](docs/contact-notes.md), [scratchpads](docs/scratchpads.md), [shared identity](docs/soul.md) and [reset scope](docs/reset-memory.md).
- **Operations** — [Logs and live views](docs/logs.md), [queries](docs/log-queries.md), [RAM retention](docs/log-retention.md) and [SQLite backup and recovery](docs/storage.md#backup-and-restore).

## Archives

[Experiment reports](docs/experiments/README.md) record past results. [Retired guides](docs/archive/README.md) and [discussion-only ideas](docs/ideas/README.md) are separate from current instructions. Use Git history for retired code.

Keep personal notes, canvases and design work in a separate workspace alongside the checkout. Git ignores `data/`, `runtime/` and [local workspace files](.gitignore). Back up important files independently. [Memory resets](docs/reset-memory.md) can remove local exports and archives inside memory directories.
