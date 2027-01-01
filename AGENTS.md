# Marionette project workflow

These instructions apply throughout this repository.

## Project direction

Build a reliable local application that can grow incrementally. Keep the design understandable without development chats. Preserve established launch commands and behavior unless the requested change requires otherwise.

## Authorization and change scope

- Keep reviews, explanations, discussions and planning read-only. If the user asks for confirmation first, investigate, propose a concrete change and wait for approval.
- Once authorized, complete the agreed work without unrelated features. Roadmap entries and [ideas](docs/ideas/README.md) do not override project rules or authorize implementation. After saving or editing an idea, wait for a separate explicit request to implement it.
- Changes to autonomy, memory-writing policy, tool execution limits or model behavior require a separate design decision.

## Authoritative documentation

Start with the [README](README.md) for current status. Use the [guide index](docs/README.md) to find the relevant component guide. Read it and the [architecture guide](docs/architecture.md) before editing. Check [setup](docs/setup.md) and [startup](STARTUP.md) for current configuration and commands.

Consult [the saved baseline](docs/baseline.md) for recovery or historical comparison. Its settings describe the tagged revision. Treat [archived guides](docs/archive/README.md) and [experiments](docs/experiments/README.md) as historical evidence.

## Architecture and folder responsibilities

Follow the [folder map](README.md#folder-map) and document new folders. Extend existing interfaces before introducing parallel implementations. Keep entry points thin and logic in the [responsible package](docs/architecture.md#reviewing-the-code).

| Location | Responsibility |
|---|---|
| `src/marionette/` | Application code. Its `tools/` package registers and binds tools. Implement each tool in the component that owns it. |
| `prompts/` and `skills/foundational/` | System guidance and original procedures |
| `scripts/native-linux/` | Reproducible setup, launch, stop and maintenance commands, including supported background operation and logging. Run directly from the Git checkout. |
| `runtime/` | Installed project environments and local runtime dependencies |
| `tests/core/` | Component tests by package and cross-component tests in `integration/` |
| `data/` | Private application state by default, including transcripts and diagnostics under `conversations/` |
| `../Marionette Workspace/` | Personal notes, canvases and design work outside the checkout |

## Development workflow

- Make small, focused changes. Update the relevant guide with the implementation. Keep current guides directly under `docs/` and reports under `docs/experiments/`.
- Give each topic one authoritative explanation. Record significant decisions and reasons in `docs/` and link them from the README. Keep the README focused on purpose, status, quick start, architecture, folder map and guide links.
- When dependencies, versions, paths or setup requirements change, update affected setup scripts, lockfiles, download manifests with checksums and rebuild instructions together. Change the core bootstrap only when affected. Verify the changed rebuild steps.

## Testing and verification

- Add regression tests for fixes. Follow [test organization](docs/architecture.md#checking-a-change), including `__init__.py` in core test subfolders.
- Run `./scripts/native-linux/verify.sh` after implementation changes. It runs [offline checks](docs/setup.md#verification) in an isolated environment. Exercise affected live paths where appropriate. Report failed, skipped and unverified checks separately.
- Use synthetic profiles and separate data directories for all tests. Never add test conversations or facts to real profiles.
- For tests outside the verifier, use a temporary home and clear inherited credentials and live connection settings. For live model checks, set `MARIONETTE_MODELS_DIR` and `MARIONETTE_APPS_DIR` to the verified shared roots before switching homes.
- Set `MARIONETTE_DATA_DIR` to disposable storage for tests. Unset `MARIONETTE_LOG_DIR` and `MARIONETTE_SETUP_DATASHEET_PATH` or point each to a disposable location. Verify [effective paths](docs/setup.md#private-paths) before launch.

## Git and recovery checkpoints

- Inspect the working tree and index before editing. Preserve unrelated work, including staged changes. Review the diff and commit only intended files with a clear message. Resolve conflicts safely. Never force-push, overwrite remote history or discard user changes without explicit permission.
- Routine commits and pushes for authorized changes need no further approval. Push to the configured GitHub remote and tracking branch. Verify the remote contains the commit before reporting success. Explain what changed, why and how it was checked. Report any check, commit or push failure and what remains local.
- Keep `baseline-v4` fixed. Preserve existing recovery tags. Creating or replacing any stable tag requires explicit approval. Follow the [checkpoint decision](docs/roadmap.md#phase-9--recovery-checkpoint-decision) and identify the exact commit, configuration, recovery instructions and verification record.

## Privacy and data protection

- Use [private paths](docs/setup.md#private-paths) and separate data directories for concurrent checkouts. Keep safe configuration examples in `.env.example`.
- Never commit secrets, `.env`, conversations, memory databases, model weights, runtime binaries, VM disks, logs or local backups. Never bypass [Git exclusions](.gitignore) to add them. Keep private values out of reports.

## Tools and foundational skills

Every new model tool must ship with a dedicated `skills/foundational/<name>/SKILL.md` in the same change. Register it in the [tool registry](src/marionette/tools/registry.py). Descriptions, prompts and private skills cannot substitute for the original.

Follow the [skills guide](docs/skills.md#what-ships). Teach when to use the tool, permissions, valid inputs, verification and failure handling with a realistic synthetic example. Update the skill when the tool changes. Test [discovery and reading](tests/core/tools/test_tool_selection.py) as owner and guest, authorized and denied calls, and no-save behavior for writers.

## Open-source independence

- Keep core operation local without required subscriptions, hosted APIs, vendor accounts or license servers. Choose free, open-source core dependencies. Verify licenses, distinguish source-available software and disclose paid restrictions before adoption. Review model licenses separately.
- Update [licenses](docs/licenses.md) in the same change for software used by the application, runtime, setup or maintenance, including required runtime dependencies. Exclude proposals and test-only or experiment-only dependencies. Document versions, setup and significant tradeoffs.
- Keep storage and memory replaceable through small interfaces. Consider maintenance, upgrades and custom code. Keep conversations, identities and memories exportable in documented portable formats with provenance.
- Test [restoration](docs/storage.md#backup-and-restore) and migration before relying on storage for real memories. Report same-version restoration and cross-database migration separately. Keep unverified requirements visible.

## Shared AI infrastructure

Before downloading or installing models or engines, inspect `~/AI Infrastructure/`. Reuse compatible installations and verified files. Check version, variant, format, precision and available checksums. A filename alone is insufficient. Obtain approval before substituting a model or precision.

- Store [weights](docs/setup.md#shared-model-storage) under `~/AI Infrastructure/AI Local Models/<Provider>/<Family>/<Parameter Size>/<Variant>/`. Use the original developer as provider and a verified variant such as `Instruct`, `Base`, `Heretic` or `Embedding`. Preserve filenames and supporting files. Separate derivatives and revisions. Record actual publisher, source URL, revision, precision and checksum in the shared library’s `catalog.json`.
- Store [engines](docs/setup.md#shared-inference-runtime) under `~/AI Infrastructure/AI Apps/Inference Engines/<Category>/<Engine>/<Version>/`. Categories include `Language Models`, `Image Generation` and `Speech`. Keep bundled libraries and licenses together.
- Preserve versions other projects use. Check consumers before overwriting, removing or relocating shared files and obtain authorization for destructive changes. Keep project code, environments and private state in their established locations. Leave system packages and GPU drivers to Linux.
- Use the same locations for setup and launch. Verify existing files before downloading replacements. Update manifests and guides and verify setup and generation after changes.

## Model configuration and evaluation

On initial setup or changes to the model, precision, reasoning mode or runtime, check the publisher’s official guidance on sampling, chat templates, token limits and reasoning. Use the recommended sampling settings for the model, mode and task. Never silently inherit defaults or previous settings. Explain quality, speed and memory tradeoffs before choosing a default. Size or popularity alone cannot justify quantization.

Document sources, [chosen settings](docs/setup.md#runtime-decision), deliberate deviations and any missing official guidance. Verify effective settings in runtime logs and server observations, then test generation. Use configuration, metadata, logs and process observations to verify system claims. Model self-reports are insufficient.

Distinguish plans from verified behavior. Report loading, functional tests, answer quality, performance and long-session reliability separately. A smoke test cannot establish all five. Keep comparison conditions consistent where practical and record what changed.

## Diagnostic RAM policy

- Keep routine diagnostics in the existing recorder’s RAM with a 500,000,000-byte raw-event rolling budget in 20,000,000-byte batches. Do not add a helper process or write routine diagnostic payloads to disk per event.
- Keep conversations durable in SQLite. Protect the latest 20 recognized errors with 20 diagnostic events before and after each where available. On orderly shutdown atomically save the surviving buffer and merge protected windows. Preserve live operator views, event IDs, bytes and timestamps across saving. Keep model snapshot access disconnected unless separately authorized.
- Document that recorder SIGKILL, OOM, OS crash or power loss can lose unsaved diagnostics. Any policy change requires an explicit decision and updates to [log retention](docs/log-retention.md) and [RAM regression tests](tests/core/persistence/test_ram_logs.py), including no routine payload writes and shutdown saving.

## Operator instruction (reset memory)

These instructions govern development-agent maintenance. Only an explicit user request authorizes deletion. **Reset** or **restart the instance** alone means restart without deleting saved memory or skills. Discussing or editing these instructions authorizes no reset.

| Explicit request | Scope while stopped |
|---|---|
| **Reset memory** | Clear personal memory only. Preserve private skills, their text and revision metadata, even if they contain personal details. |
| **Reset skills** | Remove only the private skills directory under the active data root (default `data/skills/`). Preserve memory and logs. |
| **Reset both** | Perform both scopes only when explicitly requested. |

### Stopped maintenance

1. Identify the active data and log paths, including overrides, before shutdown. Stop this checkout’s chat and Discord cleanly. Wait for all recorders to finish saving. Hold the checkout’s `data/.chat.lock` and the active data directory’s `discord/.connection.lock` throughout maintenance. Verify no other checkout or writer uses the targets. Never delete an open database.
2. Validate all requested scopes before any deletion. Limit removal to verified application paths. Never follow symlinks into unrelated files. For skills, use the [removal checks](src/marionette/skills/validation.py) to reject database overlap, symlinks, mounts, invalid metadata and unexpected entries. For memory, verify both existing permanent UUIDs and the owner mapping. Stop and report ambiguity.
3. Preserve source, documentation including historical prompts, configuration, Discord credentials, environments, weights, inference runtimes, downloads, unrelated files and the diagnostic policy. Discord-hosted messages, system backups and backups outside the project require separate deletion authorization. Local deletion cannot guarantee secure erasure.

**Apply only the requested scopes.** For a skills reset, remove only validated private skill entries and their directories. For a memory reset, complete all of the following steps.

- Preserve the soul UUID with an empty name and description and only the required blank initial snapshot. Preserve Phat’s UUID, name `Phat`, linked Discord account IDs and owner status. Keep only required schema metadata and fresh reset timestamps. Clear other personal fields, previous revisions and all other profiles. Never generate replacement UUIDs.
- Clear active context, conversations, logs, diagnostics, protected error windows, all contact notes including Phat’s and stale session state. Restore an empty valid database schema, handling WAL/SHM sidecars safely after shutdown.
- Remove project-local backups, exports, archives and revision copies of cleared memory, including under `conversations/`, `contacts/`, `contact_notes/` and `soul/`. Never silently create a backup retaining erased memory.
- Confirm unchanged UUIDs and owner mapping, only Phat’s profile, a blank soul and no old revisions, notes or local memory copies. Check SQLite integrity and confirm zero sessions, messages, events, diagnostic batches and protected evidence.

For every reset, verify the requested private state is gone, retained state is preserved and `skills/foundational/` remains intact. Report the result without private values. Leave the application stopped unless the user requested a restart.

### Live application commands

Never substitute a live command for stopped maintenance. The owner can use `/resetmemory`, `/resetskills` or `/resetall` in the terminal or a Discord DM. Memory and combined resets keep the model and session active and coordinate recorder generations with the database open. Extra owner or account fields can survive and unrelated files inside reset directories can be removed. See the [live reset guide](docs/reset-memory.md) for authorization, failure handling and retained metadata.
