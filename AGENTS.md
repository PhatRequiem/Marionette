# Project workflow

These instructions apply throughout this repository.

## Direction and change scope

- Future scaling is intended. Prioritize a reliable, understandable base and incremental additions; simplicity must not be mistaken for abandoning scalability.
- Consult README.md, docs/baseline.md, and the relevant component guide before making changes. Treat experiment reports as historical evidence, not current configuration. Preserve established launch commands and behavior unless the requested change requires otherwise.
- When the user requests discussion or confirmation first, investigate and present a concrete proposal without editing. Once implementation is authorized, complete the agreed scope without adding unrelated features.

- Treat `docs/ideas/` as discussion-only notes. Saving or editing an idea does not authorize implementation; require a separate explicit user instruction before acting on it. Ideas do not override the current baseline or project rules.

## Skills for new tools

- Every new tool available to Marionette must ship with a dedicated foundational skill in `skills/foundational/<name>/SKILL.md` in the same change. Tool descriptions and system prompts alone do not satisfy this requirement.
- Follow [the skills guide](docs/skills.md). Teach when to use the tool, required permissions, valid inputs, how to verify results and how to handle failures. Include a realistic example using synthetic data.
- Verify that Marionette can discover and read the skill. Keep it current when the tool changes.

## Complete and sync changes

- Work in small, focused changes. Run appropriate checks, update relevant documentation, and review the diff.
- Commit only intended files with a clear message, then push to the configured GitHub remote and tracking branch. Routine commits and pushes are authorized without asking again.
- Verify the remote contains the commit before reporting success. If checks, committing, or pushing fail, report the problem and what remains local.
- Preserve unrelated user changes. Never force-push, overwrite remote history, or discard user changes without explicit permission; resolve conflicts safely.
- Review-only and explanatory requests do not require edits or commits.
- Explain what changed, why, and how it was checked. Distinguish planned features from verified behavior.

## Protect private files

- Never commit secrets, `.env`, conversations, memory databases, model weights, runtime binaries, VM disks, logs, or local backups. Do not bypass `.gitignore` to add them.
- Keep private application data under `data/` and safe configuration examples in `.env.example`.
- Use synthetic profiles and separate data directories for tests. Never add test conversations or facts to real profiles.

## Preserve long-term independence

- Choose free, open-source dependencies for core software. Verify actual licenses; distinguish open source from source available, and disclose paid feature restrictions before adoption. Review model licenses separately.
- Keep `docs/licenses.md` limited to software actively used by the application, runtime, setup, and maintenance workflows, including required runtime dependencies. Update it in the same change when those dependencies change. Exclude proposed tools and dependencies used only in tests or experiments, even if those tests have run.
- Keep core operation local, without required subscriptions, hosted APIs, vendor accounts, or license-server access.
- Keep conversations, identities, and memories exportable in documented, portable formats with provenance. Test backup restoration and migration before relying on a storage system for real memories. Report same-version restoration and cross-database migration separately; keep unverified requirements visible.
- Keep storage and memory integrations replaceable through small interfaces. Weigh project maintenance, upgrade paths, and custom-code burden alongside features; open source alone does not guarantee future support.
- Record dependency versions, setup steps, and significant tradeoffs in project documentation so another maintainer can rebuild and operate Marionette.
- When dependencies, download versions, paths, or setup requirements change, update the affected component's setup/bootstrap scripts, lockfiles, download manifests (including checksums), and rebuild instructions in the same change. Change the core bootstrap only when affected; verify the changed rebuild steps.

## Shared AI infrastructure

- Before downloading or installing an AI model or inference engine, check the existing shared libraries under `~/AI Infrastructure/`. Reuse a compatible installation or verified model file when available.
- Verify compatibility using the required version, model variant, format, precision, and checksum where available. Matching filenames alone are not enough. Do not substitute a different model or precision without approval.
- Store model weights under `~/AI Infrastructure/AI Local Models/<Provider>/<Family>/<Parameter Size>/<Variant>/`. Use appropriate variants such as `Instruct`, `Base`, `Heretic`, or `Embedding`, based on verified source information. Preserve original filenames and keep supporting files together.
- Provider means the original model developer. Record the actual download publisher, source URL, revision, precision, and checksum in the shared library’s `catalog.json`. Keep distinct derivatives or revisions in separate subfolders.
- Store inference engines under `~/AI Infrastructure/AI Apps/Inference Engines/<Category>/<Engine>/<Version>/`. Categories include `Language Models`, `Image Generation`, and `Speech`. Keep each installation’s bundled libraries and licenses together.
- Preserve versions required by other projects. Do not overwrite, remove, or relocate shared files without checking their consumers and obtaining authorization for destructive changes.
- Keep project-specific code, environments, credentials, conversations, profiles, and memories in their established project locations. System packages such as Vulkan and GPU drivers remain managed by Linux.
- Make setup and launch scripts use the same shared locations. Setup should verify and reuse existing files before downloading replacements. Update relevant manifests and documentation, and verify setup and generation after changes.

## Model configuration and sampling

On initial setup or changes to the model, weight precision, reasoning mode, or runtime, review the model publisher's official guidance for sampling, chat templates, token limits, and reasoning handling. Use the recommended sampling settings for the selected model, mode (thinking or non-thinking), and task. Do not silently inherit runtime defaults or the previous model's settings. Explain material quality, speed, and memory tradeoffs before selecting a default. Do not choose quantization solely because it is common or smaller. Verify the effective settings in the runtime logs, document the source and any deliberate deviations, and test generation before calling the change complete. If official recommendations are unavailable, state that explicitly and document the chosen settings.

## Evidence and evaluation

- Distinguish successful loading, functional tests, answer quality, performance, and long-session reliability. A passing smoke test does not establish all five. When comparing configurations, keep other variables consistent where practical and record what changed.
- Use configuration, model metadata, runtime logs, and process observations to establish how the system works. The model's statements about its identity, hardware, hosting, or capabilities are not verification.

## Organize for human maintainers

Keep the project understandable without reading development chats.

1. **Clear folder responsibilities:** Follow the folder map in the README and document new folders. Keep application guides directly under `docs/`; keep platform-specific launch and setup scripts under `scripts/native-linux/`. Store session transcripts and diagnostic logs under `data/conversations/`; keep project-specific tools under `runtime/` and shared inference engines in the shared AI infrastructure locations above.
2. **Concise documentation:** Keep the main README focused on purpose, status, quick start, architecture, folder map, and guide links. Give each topic one authoritative explanation and link to it. Put experiment reports under `docs/experiments/`.
3. **Repeatable scripts:** Save documented setup, start, and stop commands in `scripts/`, including supported background operation and logging.
4. **Documented decisions:** Record significant architecture choices and their reasons in `docs/`, linked from the README.
5. **Source and operation:** Native Linux runs directly from its Git checkout using scripts/native-linux/. Keep setup and operation reproducible from this checkout.

## Diagnostic RAM policy

- Routine diagnostic capture must remain in the existing recorder's RAM: a 500,000,000-byte raw-event rolling budget in 20,000,000-byte batches. Do not silently restore per-event disk logging or add a helper process.
- Keep conversations durable in SQLite. Save the surviving diagnostic buffer and protected latest-20 error windows on orderly recorder shutdown; keep 20 events before/after each recognized error. Document that recorder SIGKILL, OOM, OS crash, or power loss can lose unsaved RAM.
- Preserve live operator views and IDs across shutdown saving. Keep model snapshot access disconnected unless separately authorized.
- Any change to this storage/durability policy requires an explicit decision and updates to docs/log-retention.md and the RAM recorder regression tests, including the no-routine-payload-writes and shutdown-save checks.

## Operator instruction: reset memory

When the user explicitly asks to **reset memory**, perform this fresh personal-data reset. This is an instruction to the development agent, not a model tool or in-chat slash command. Requests to **reset** or **restart the instance** alone mean restarting the application without deleting saved memory. Discussion or editing these instructions alone does not authorize a reset.

- Stop this checkout's main chat and Discord cleanly, wait for all recorders to finish shutdown saving, and hold the existing chat/connection locks during maintenance. Never delete an open database or allow shutdown writers to recreate cleared logs afterward.
- Preserve the soul's existing permanent UUID. Reset its name and personal description to empty, and remove all previous revisions; retain only the minimal blank initial snapshot required by the schema. Do not generate a replacement UUID.
- Preserve Phat's existing contact UUID, name `Phat`, linked Discord account ID(s), and owner status. Clear other personal fields and all other contact profiles. Keep only required schema metadata and fresh reset timestamps.
- Clear all active conversation context, saved conversations, logs, diagnostics, protected error windows, the soul and all contact notes (including Phat's), and stale session state. Reset the conversation database to an empty valid schema, including safe handling of its WAL/SHM sidecars after shutdown.
- Remove project-local backups, exports, archives, and revision copies of the cleared memory as well, including copies under `data/conversations/`, `data/contacts/`, `data/contact_notes/`, and `data/soul/`. Do not silently make a new backup that retains the erased memory. Scope deletion to verified application memory paths; inspect any configured alternate data/log locations before acting, and do not follow symlinks into unrelated files.
- Preserve source code, documentation (including historical starting-prompt references), configuration, Discord bot credentials, installed environments, model weights, inference runtimes, downloads, and unrelated files. This operation does not alter the diagnostic RAM retention policy.
- Do not delete Discord-hosted messages, system backups, or backups outside the project without separate authorization. Local file deletion is not a secure-erasure guarantee.
- Verify both UUIDs and Phat's Discord/owner mapping are unchanged; only Phat's contact profile remains; soul name/description are empty; old revisions, contact notes, and local memory copies are gone; and the database has no session, message, or event records. Keep private values out of Git and reports. Leave the application stopped unless the user asks to restart it, and report the result.

A stopped memory-only reset preserves `data/skills/`, including private text and revision metadata. For an explicitly requested skills-only reset, stop cleanly, hold the same locks, verify the active data directory and remove only its private skills directory without following symlinks. A combined reset includes both scopes. Verify that tracked `skills/foundational/` remains intact and the requested private state is gone. Do not infer a combined reset from a request to reset memory alone.

### In-application reset command

Owner-only terminal/Discord commands `/resetmemory`, `/resetskills` and `/resetall` handle memory, skills and combined resets respectively. Memory and combined resets perform the memory scope above while keeping the model loaded and the live connection/session metadata active, coordinating recorder generation boundaries rather than deleting open database files. See `docs/reset-memory.md` for authorization, failures, and retained live session metadata. Development-agent requests to stop/reset/relaunch still use the orderly stopped maintenance procedure above.
