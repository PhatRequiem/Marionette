# Native Linux terminal chat

For optional owner browsing run `./scripts/native-linux/setup-browser.sh` before main chat. See [Chromium setup](browser.md).

## Requirements and repeatable installation

Run from the Git checkout. This setup targets x86_64 Linux and Python 3.12 or newer with the standard-library `sqlite3` module and tarfile extraction filters. The pinned NumPy needs 3.12+. The optional Discord environment requires Python 3.13+ for the pinned audioop-lts. Use Python 3.13+ for both environments on a new machine with Discord. The verified host uses Python 3.14.10 and Arch Linux. Runtime shared libraries: glibc, GCC runtime, OpenSSL 3, zlib, Brotli, Zstandard, Vulkan loader, and a working Vulkan driver. Setup also requires `uv` to install the hash-locked Qwen-Agent environment under `runtime/agent/`. Logging also requires Bash, util-linux `script` and `flock` (verified version 2.42.4), GNU coreutils, `xdg-terminal-exec`, and a configured desktop terminal. The verified default terminal is Kitty. Setup checks that the required commands and extraction filters exist. The launcher also uses Python’s standard library to read runtime/model paths from the manifest. The host already provided these; no system packages or services were installed.

```bash
python scripts/native-linux/setup.py
./scripts/native-linux/chat.sh
```

The setup downloads upstream llama.cpp's Vulkan binary release b12211 and HauhauCS Qwen3.5-9B Uncensored Aggressive Q4_K_M GGUF, derived from Qwen/Qwen3.5-9B. Exact URLs, model revision, and SHA-256 checksums are in `scripts/native-linux/downloads.json`. Downloads are verified before use. Setup verifies existing downloads and installed runtime files against the pinned archive without rewriting them. A new runtime is extracted into a staging directory and moved into place only after validation. Concurrent setup runs in the same checkout are rejected. It requires roughly 6 GB plus runtime/archive space and internet access on first installation. Downloads use temporary files and are published only after checksum verification. A failed download leaves any previous target intact; the next setup run restarts the download. A force-killed setup may leave an unused `.part` file.

The upstream prebuilt release avoids requiring a local compiler toolchain. This is a reproducible installation of pinned binaries, not a claim of reproducible compilation. To verify or complete installation, rerun setup; to recreate on another machine, clone the project, satisfy the documented Linux requirements, and run the same setup. GPU driver compatibility must be checked on that machine. If setup detects altered or missing files in an existing runtime, it stops rather than overwrite potentially running binaries. Close chats, move that version’s directory out of the [shared runtime folder](#shared-inference-runtime), and rerun setup to restore it from the verified archive.

## Shared inference runtime

Setup and chat use `~/AI Infrastructure/AI Apps/Inference Engines/Language Models/llama.cpp/` for the inference engine. The manifest's runtime `directory`, `version`, and `executable` select `b12211/llama-b12211/llama-server` inside that folder. Keep the whole version directory together: it includes the executables, bundled Vulkan backend libraries, library links, and licenses. System Vulkan and GPU driver packages remain managed by Linux.

Setup creates a missing version from the checksum-verified archive, or verifies an existing installation without overwriting it. The archive cache remains in the checkout's `data/downloads/`. See the [relocation report](experiments/shared-infrastructure-relocation-2026-11-10.md) for the completed move and its verification.

To use a different app library, set `MARIONETTE_APPS_DIR` to its absolute root for both setup and chat. It replaces the `AI Apps` folder, not the `llama.cpp` folder:

```bash
export MARIONETTE_APPS_DIR="/path/to/AI Apps"
python scripts/native-linux/setup.py
./scripts/native-linux/chat.sh
```

Leave it unset for the default above. Each project pins its runtime version independently; keep versions needed by other applications. Stop all users of a version before moving or repairing it. Sharing the installation does not create a shared running server: Marionette still starts and stops its own loopback server with each chat.

## Shared model storage

Setup and chat both use `~/AI Infrastructure/AI Local Models/Qwen/Qwen3.5/9B/Uncensored/HauhauCS-Aggressive/0a41c68809d375475f954be12ba7c40efa56c2a9/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf` by default. The home directory belongs to the user running the command; no username is hardcoded. The model's `directory` and `filename` in `scripts/native-linux/downloads.json` select its location within the shared library. Setup creates missing folders and verifies an existing model against the pinned checksum. A mismatching shared file stops setup before any model download. Check its consumers and choose a separate library or obtain authorization for repair. Setup serializes model installation across checkouts by locking the library directory. It publishes new files using same-directory hard links and atomically updates `catalog.json` with source, publisher, revision, precision, byte size and checksum. Matching entries are reused. Conflicts require operator review. Moving or cloning the checkout does not duplicate the weights.

The library sits beside `~/AI Infrastructure/AI Apps/`. The capitalization of `AI Infrastructure` matters on Linux.

To use a different library, set `MARIONETTE_MODELS_DIR` to its absolute root path for **both** setup and chat. Quote paths containing spaces:

```bash
export MARIONETTE_MODELS_DIR="/path/to/AI Infrastructure/AI Local Models"
python scripts/native-linux/setup.py
./scripts/native-linux/chat.sh
```

Leave the variable unset to use the default home folder. The llama.cpp runtime uses the [shared app library](#shared-inference-runtime); its verified download archive remains in `data/downloads/`. Models and shared runtime binaries are outside Git. Each project chooses its own model and settings even when sharing weights. Do not replace or move shared files while applications are using them.

The shared library is organized as `Provider/Family/Size/Variant/`, keeping original filenames. Provider means the original developer; conversion publishers are recorded separately in the library's `catalog.json`. The current layout is:

```text
Qwen/Qwen3.5/4B/Instruct/            Q4_K_M and BF16
Qwen/Qwen3.5/9B/Instruct/            Q4_K_M
Qwen/Qwen3.5/9B/Uncensored/HauhauCS-Aggressive/<revision>/  selected Q4_K_M
Qwen/Qwen3-Embedding/0.6B/Embedding/ Q8_0
BAAI/bge-en-v1.5/33.4M/Embedding/    BGE small ONNX and supporting files
```

`Instruct` is the local category for Qwen's post-trained chat/reasoning models, as described in the official [4B](https://huggingface.co/Qwen/Qwen3.5-4B) and [9B](https://huggingface.co/Qwen/Qwen3.5-9B) model cards; the official model names have no Instruct suffix. BGE's provider and size follow its [model card](https://huggingface.co/BAAI/bge-small-en-v1.5). No Base or Heretic variants are installed. Future variants can use those folders under the appropriate size, with modified models further separated by derivative author/model name. Keep distinct revisions and precision formats separate; BF16 and Q4 are different representations of the same post-trained model, not Base versus Instruct.

Historical reports and the fixed `baseline-v3` tag still describe the previous checkout-local model paths. An old checkpoint's setup will use its old location; follow this guide for the current checkout. The retained BF16 file is not automatically downloaded by current setup. Back it up separately if wanted; moving models on the same disk is not a backup.

## Source layout

The [application package](../src/marionette) runs directly from the checkout. The [package map](../README.md#reviewing-the-code) groups modules by responsibility so related changes stay together. The terminal in `interfaces/` supplies a callback to render replies. This lets the terminal and Discord share the conversation rules in `chat/` without tying model inference to a particular display. For diagnostics, `logs/` classifies and presents events while `persistence/` controls retention and SQLite writes.

Use absolute imports such as `from marionette.memory.contacts import ContactProfiles`. Keep each `__init__.py` free of dependency imports so the recorder, agent, browser and Discord environments can load their own components independently. For an interactive Python session from the checkout, run `PYTHONPATH=src runtime/agent/bin/python -P`.

The scripts still launch files directly under `src/marionette/`. These entry points use [`_checkout.py`](../src/marionette/_checkout.py) to find `src/` without installing the package or changing the caller’s working directory. For example, [`storage.py`](../src/marionette/storage.py) forwards the existing command to [`persistence/storage.py`](../src/marionette/persistence/storage.py). Import the implementation with `from marionette.persistence.storage import Store`.

[`paths.py`](../src/marionette/paths.py) supplies checkout locations and resolves private data, log and datasheet overrides. Setup, chat and opt-in evaluations use the same shared library rules and download manifest. [`preflight.py`](../src/marionette/preflight.py) follows local imports from chat’s entry points, including imports inside functions. This lets it catch missing files without importing third-party packages. When adding a separately launched entry point, include it in this check. Register required prompt filenames in `Prompt` and use those same names in inference. Missing or blank prompts stop chat before it creates a session. Runtime inspection commands such as `--version` bypass this check.

The [native Linux scripts](../README.md#reviewing-the-code) and their pinned manifests live in `scripts/native-linux/`. Core application tests live in `tests/core/` and optional Discord transport tests in `tests/discord/`. llama.cpp lives in the shared app library, the optional Discord environment stays under `runtime/discord/`, and private data stays under `data/`. Use the same setup and launch commands after moving or cloning the complete checkout.

## Operation

For everyday launch, chat, and exit commands, see [STARTUP.md](../STARTUP.md).

The launcher resolves paths relative to itself and can be invoked from any directory. It uses util-linux `script` to record the terminal and `flock` to prevent duplicate sessions, with a Python terminal client and `llama-server` running in the foreground. Three separate desktop terminals follow connections/requests, model processing and reasoning from the existing recorder’s RAM, with saved SQLite fallback. The client starts its own HTTP server process on `127.0.0.1` at a temporary port. It stops with the chat process; no separate daemon or systemd unit is installed. Other local programs can reach this endpoint while chat is running. It has no API authentication; do not expose it to the network. The address is saved in the connections/requests log.

- The [soul](soul.md) and diagnostic guidance supply system context. See [context rollover](context.md) for preparation, budgeting, and failure behavior.
- Active model history lasts only for this process; [contact notes](contact-notes.md) persist and are supplied per message. Saved SQLite messages do not enable automatic resume or recall.
- Chat uses `--offline` for model loading; loopback HTTP still operates. No hosted API or login is needed.
- `data/conversations/marionette.sqlite3` stores sessions, structured conversation messages, original terminal output, Discord events, and the runtime/client diagnostic buffer saved at shutdown. The server and model windows share unknown and runtime error records. The third window streams reasoning and tool summaries from the same recorder.
- The launcher records exact arguments, runtime/recorder versions, start/end and exit status. Runtime `--verbose --log-prefix --log-timestamps` remains unchanged. Terminal control bytes are retained; original diagnostic bytes remain within the rolling RAM buffer until expired or saved at shutdown.
- Python must provide its standard-library `sqlite3` module (verified SQLite 3.54.1 on this host). Core setup imports it; both environment setup scripts verify it. No pip package or download-manifest change is needed.
- Export the same absolute `MARIONETTE_DATA_DIR` for chat, Discord setup and launch, storage and log queries. It defaults to the checkout’s `data/` and controls private profiles, notes, skills, Discord config, session sockets, the [private setup report](setup-datasheet.md) and the default `conversations/` directory. `MARIONETTE_LOG_DIR` overrides the database directory for chat, storage and log queries. Memory reset requires the normal database location within the active data directory. The report defaults to `data/setup-datasheet.md`. Set `MARIONETTE_SETUP_DATASHEET_PATH` to override it for both chat and queries. Explicit query CLI flags take precedence. No tests should use personal profiles.
- Data remains private and Git-ignored. Diagnostics use [RAM-backed 20 MB logical batches with a 500 MB rolling payload budget and protected failure windows](log-retention.md); conversation and terminal/Discord transcript storage remains uncapped. A forced kill can leave an incomplete session. Use [SQLite backup/export](storage.md), not a plain copy of a live database; WAL sidecars may hold committed records.

For log formats, colors, saved-file viewing, and recovery, see [Reading the logs](logs.md).

The default device is Vulkan0, verified as the RX 7900 XT on this machine. Check device ordering after driver/hardware changes:

```bash
./scripts/native-linux/chat.sh --list-devices
```

Select another enumerated GPU with `MARIONETTE_DEVICE=Vulkan1 ./scripts/native-linux/chat.sh`. A CPU alternative is `MARIONETTE_DEVICE=none ./scripts/native-linux/chat.sh --gpu-layers 0`; CPU performance has not been benchmarked.

## Choices and updates

The 9B Q4_K_M file uses 5,627,044,224 bytes. It takes more memory than the earlier 4B Q4 model and may run more slowly. Mixed 4-bit quantization trades numerical precision for space on the 20 GB GPU, leaving more room for context and runtime buffers than higher precision 9B weights. The existing 4B files stay available. This setup is text-only.

When updating, change the download manifest, launcher paths, setup behavior if needed, license/version records, and these instructions together. Verify upstream checksums, reinstall, and test offline generation and interactive exit before committing. Models, runtime binaries, downloads, logs, and private data must stay out of Git.

## Runtime decision

Use `llama-server` from the same pinned b12211 Vulkan archive, managed by the standard-library Python client in `src/marionette/session.py`. The client uses the pinned Qwen-Agent environment and requires no persistent service. At startup, select a saved terminal profile or add a new one; [identity mapping](contacts.md) explains the private UUID registry and Discord link. The client handles typed messages, streams replies, and retains the history that fits for each separate conversation. See [commands](../STARTUP.md#commands) for chat and owner controls.

The model's native template is used with thinking enabled. The [soul](soul.md) and diagnostic guidance supply the system prompt. The automatic [setup datasheet](setup-datasheet.md) is available through [query_logs](log-queries.md). See [context rollover](context.md) for token budgeting and failure behavior. Context shifting is disabled; rollover prepares a shorter structured conversation between turns while keeping the model loaded. The manifest selects the weights for setup and launch. The client reads the loaded model alias or filename from the local server’s /props response for chat requests.

The context is 65,536 tokens with a 32,768-token combined thinking-and-answer allowance and no separate thinking cap. Greetings share the same settings. Runtime and model versions are pinned in the manifest. Restart chat after client updates to use the new code.

Sampling follows [Qwen3.5-9B's general-thinking guidance](https://huggingface.co/Qwen/Qwen3.5-9B#best-practices): temperature 1.0, top-p 0.95, top-k 20, min-p 0, presence penalty 1.5, and repetition penalty 1.0. The launcher sets `--repeat-last-n 65536` so llama.cpp applies the presence penalty across up to 65,536 tokens rather than its default last 64 tokens. These settings can reduce repetition but do not guarantee short reasoning or accurate answers.

The [HauhauCS model card](https://huggingface.co/HauhauCS/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive) recommends temperature 0.6 for thinking and at least 128K context. For conversational use we follow the original Qwen general-thinking sampler above and retain V4’s 65,536-token limit to bound memory use. The shorter window limits long prompts and reasoning. Only final answers and user inputs carry over to the next turn.

## Verification

After agent setup, run [`./scripts/native-linux/verify.sh`](../scripts/native-linux/verify.sh). It checks each shell script and Python source, then runs the core suite, including local Markdown links, foundational skill discovery and reads, and all 20 offline search cases. When the optional environments are installed, it runs mocked Discord tests and checks that the isolated Selenium driver rejects an empty request before opening Chromium. Missing optional environments are reported as skips. A failed check exits nonzero.

The verifier gives tests a temporary home and separate data and datasheet paths. Synthetic launchers use disposable checkouts. Local TCP and Unix sockets are required. These checks run without internet access, GPU inference, a browser session or a Discord login.

From the checkout root, use `unittest` so [the test helper](../tests/checkout.py) can load the same package as the launchers. Run either suite with verbose output or select a single module.

```bash
runtime/agent/bin/python -m unittest discover -s tests/core -v
runtime/discord/bin/python -m unittest discover -s tests/discord -v
runtime/agent/bin/python -m unittest tests.core.test_startup -v
```

If you run a test file directly, expose the checkout root for shared fixtures with `PYTHONPATH=. runtime/agent/bin/python tests/core/test_startup.py`.

Before the cleanup, revision `a91fc32` passed 307 core tests, 22 mocked Discord tests and all 20 offline search cases with Python 3.14.10. The configured model and runtime are described [above](#runtime-decision). See the [historical V4 baseline](baseline.md) for earlier results and [behavioral evaluation](skills.md#behavioral-evaluation) for separate opt-in model tests.

On 2026-12-28 offline setup verified the shared weights and b12211 installation. An isolated launcher test on the RX 7900 XT confirmed 9B metadata, all 33 layers on Vulkan, the embedded chat template, 65,536 tokens, and the sampling values above. It produced reasoning and the correct arithmetic answer, saved a synthetic note through the contact-notes tool, and stopped the server on exit. This check did not measure comparative quality, refusal behavior, long sessions or context rollover.

The [Q4 return](experiments/q4-return.md) and [BF16 measurements](experiments/bf16-switch.md) describe earlier 4B configurations.

See [Qwen-Agent coordination](qwen-agent.md) for the existing tool loop.
