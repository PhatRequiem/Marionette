# Native Linux terminal chat

For optional owner browsing run `./scripts/native-linux/setup-browser.sh` before main chat. See [Chromium setup](browser.md).

## Requirements and repeatable installation

Run from the Git checkout. This setup targets x86_64 Linux and Python 3.12 or newer with the standard-library `sqlite3` module and tarfile extraction filters. The pinned NumPy needs 3.12+. The optional Discord environment requires Python 3.13+ for the pinned audioop-lts. Use Python 3.13+ for both environments on a new machine with Discord. The verified host uses Python 3.14.10 and Arch Linux. Runtime shared libraries: glibc, GCC runtime, OpenSSL 3, zlib, Brotli, Zstandard, Vulkan loader, and a working Vulkan driver. Setup also requires `uv` to install the hash-locked Qwen-Agent environment under `runtime/agent/`. Logging also requires Bash, util-linux `script` and `flock` (verified version 2.42.4), GNU coreutils, `xdg-terminal-exec`, and a configured desktop terminal. The verified default terminal is Kitty. Setup checks that the required commands and extraction filters exist. The launcher also uses Python’s standard library to read runtime/model paths from the manifest. The host already provided these; no system packages or services were installed.

```bash
python scripts/native-linux/setup.py
./scripts/native-linux/chat.sh
```

The setup downloads upstream llama.cpp's Vulkan binary release b12211 and HauhauCS Qwen3.5-9B Uncensored Aggressive Q4_K_M GGUF, derived from Qwen/Qwen3.5-9B. Exact URLs, model revision, and SHA-256 checksums are in `scripts/native-linux/downloads.json`. Downloads are verified before use. Setup verifies existing downloads and installed runtime files against the pinned archive without rewriting them. A new runtime is extracted into a staging directory and moved into place only after validation. Concurrent setup runs in the same checkout are rejected. It requires roughly 6 GB plus runtime/archive space and internet access on first installation. Downloads use temporary files and are published only after checksum verification. A failed download leaves any previous target intact; the next setup run restarts the download. A force-killed setup may leave an unused `.part` file.

The upstream prebuilt release avoids requiring a local compiler toolchain. This is a reproducible installation of pinned binaries, not a claim of reproducible compilation. To verify or complete installation, rerun setup; to recreate on another machine, clone the project, satisfy the documented Linux requirements, and run the same setup. GPU driver compatibility must be checked on that machine. If setup detects altered or missing files in an existing runtime, it stops rather than overwrite potentially running binaries. Identify the other consumers of the [shared runtime](#shared-inference-runtime) and coordinate a repair before moving files. Setup can recreate a missing version from the verified archive.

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

The application runs directly from the checkout. The [architecture guide](architecture.md) maps the [scripts](architecture.md#entry-points) and [packages](architecture.md#reviewing-the-code) and explains [import conventions](architecture.md#python-conventions). For an interactive Python session from the checkout, run `PYTHONPATH=src runtime/agent/bin/python -P`.

[Path resolution](../src/marionette/paths.py) is shared by setup, chat and opt-in evaluations. [Preflight](../src/marionette/preflight.py) checks required local sources, guidance prompts and the registered tools’ foundational skills before creating a chat session. Runtime inspection commands such as `--version` bypass this check.

## Operation

For everyday launch, chat, and exit commands, see [STARTUP.md](../STARTUP.md).

The [launcher](../scripts/native-linux/chat.sh) resolves paths relative to itself and runs in the foreground. It records terminal output with util-linux `script`. The client starts `llama-server` on a temporary port at `127.0.0.1` and stops it on exit. Model loading uses `--offline`. The local HTTP endpoint has no API authentication. Keep it on loopback.

Main chat opens three [live views](logs.md). The launcher records arguments, versions, start and end times, exit status and terminal control bytes. Runtime flags include `--verbose --log-prefix --log-timestamps`. [SQLite](storage.md) stores conversation records and terminal and Discord output. Routine diagnostics use the [recorder’s RAM](log-retention.md) until orderly shutdown. A forced kill can lose unsaved diagnostics. Use the [SQLite backup procedure](storage.md#backup-and-restore) to include committed WAL data.

### Private paths

Use the same absolute overrides for setup and every process that needs the corresponding state. The defaults are relative to the checkout. Keep custom paths private and outside tracked source directories. **Use a separate data directory for each running checkout.** The chat lock belongs to the checkout. It cannot protect a shared directory from a second checkout.

| Override | Default | Applies to |
|---|---|---|
| `MARIONETTE_DATA_DIR` | `data/` | Contacts, notes, soul, private skills, browser sessions, Discord configuration, session sockets and the defaults below |
| `MARIONETTE_LOG_DIR` | `conversations/` under the active data directory | The `marionette.sqlite3` database used by chat, [scratchpads](scratchpads.md), storage and queries. [Live memory reset](reset-memory.md) requires the standard location. |
| `MARIONETTE_SETUP_DATASHEET_PATH` | `setup-datasheet.md` under the active data directory | The [private setup report](setup-datasheet.md) used by chat and queries |

Explicit [query options](log-queries.md#run-a-form) take precedence. The checkout’s `data/downloads/` cache and `data/.chat.lock` stay in place even with an alternate data directory.

### Device selection

The default device is Vulkan0, verified as the RX 7900 XT on this machine. Check device ordering after driver/hardware changes:

```bash
./scripts/native-linux/chat.sh --list-devices
```

Select another enumerated GPU with `MARIONETTE_DEVICE=Vulkan1 ./scripts/native-linux/chat.sh`. A CPU alternative is `MARIONETTE_DEVICE=none ./scripts/native-linux/chat.sh --gpu-layers 0`; CPU performance has not been benchmarked.

## Choices and updates

The 9B Q4_K_M file uses 5,627,044,224 bytes. It takes more memory than the earlier 4B Q4 model and may run more slowly. Mixed 4-bit quantization trades numerical precision for space on the 20 GB GPU, leaving more room for context and runtime buffers than higher precision 9B weights. The existing 4B files stay available. This setup is text-only.

When updating, change the download manifest, launcher paths, setup behavior if needed, license/version records, and these instructions together. Verify upstream checksums, reinstall, and test offline generation and interactive exit before committing. Models, runtime binaries, downloads, logs, and private data must stay out of Git.

## Runtime decision

The [session client](../src/marionette/session.py) runs in the pinned Qwen-Agent environment and manages `llama-server` from the b12211 Vulkan archive. No persistent service is required. At startup, select a saved terminal profile or add a new one; [identity mapping](contacts.md) explains the private UUID registry and Discord link. The client handles typed messages, streams replies, and retains the history that fits for each separate conversation. See [commands](../STARTUP.md#commands) for chat and owner controls.

The model’s native template runs with thinking enabled. See [tool coordination](qwen-agent.md) for system guidance. The automatic [setup datasheet](setup-datasheet.md) is available through [query_logs](log-queries.md). See [context rollover](context.md) for token budgeting and failure behavior. Context shifting is disabled; rollover prepares a shorter structured conversation between turns while keeping the model loaded. The manifest selects the weights for setup and launch. The client reads the loaded model alias or filename from the local server’s /props response for chat requests.

The context is 65,536 tokens with a 32,768-token combined thinking-and-answer allowance and no separate thinking cap. Greetings share the same settings. Runtime and model versions are pinned in the manifest. Restart chat after client updates to use the new code.

Sampling follows [Qwen3.5-9B's general-thinking guidance](https://huggingface.co/Qwen/Qwen3.5-9B#best-practices): temperature 1.0, top-p 0.95, top-k 20, min-p 0, presence penalty 1.5, and repetition penalty 1.0. The launcher sets `--repeat-last-n 65536` so llama.cpp applies the presence penalty across up to 65,536 tokens rather than its default last 64 tokens. These settings can reduce repetition but do not guarantee short reasoning or accurate answers.

The [HauhauCS model card](https://huggingface.co/HauhauCS/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive) recommends temperature 0.6 for thinking and at least 128K context. For conversational use we follow the original Qwen general-thinking sampler above and retain V4’s 65,536-token limit to bound memory use. The shorter window limits long prompts and reasoning. Active history retains user inputs with sender metadata and final answers. See [what stays in context](context.md#per-message-safety-and-limitations).

## Verification

After agent setup, run [`./scripts/native-linux/verify.sh`](../scripts/native-linux/verify.sh). It checks each shell script and Python source, then runs the core suite, including local Markdown links, foundational skill discovery and reads, and all 20 offline search cases. When the optional environments are installed, it runs mocked Discord tests and checks that the isolated Selenium driver rejects an empty request before opening Chromium. Missing optional environments are reported as skips. A failed check exits nonzero.

The verifier gives tests a temporary home and separate data and datasheet paths. Synthetic launchers use disposable checkouts. Local TCP and Unix sockets are required. These checks run without internet access, GPU inference, a browser session or a Discord login.

From the checkout root, use `unittest` so [the test helper](../tests/checkout.py) can load the same package as the launchers. Run either suite, a [component](architecture.md#checking-a-change) or a single module.

```bash
runtime/agent/bin/python -m unittest discover -s tests/core -v
runtime/discord/bin/python -m unittest discover -s tests/discord -v
runtime/agent/bin/python -m unittest discover -s tests/core/chat -v
runtime/agent/bin/python -m unittest tests.core.integration.test_startup -v
```

If you run a test file directly, expose the checkout root for shared fixtures with `PYTHONPATH=. runtime/agent/bin/python tests/core/integration/test_startup.py`.

See the [experiment index](experiments/README.md) for the [9B launch and pre-cleanup checks](experiments/setup-verification.md), earlier 4B measurements and evaluations of specific tools. [Behavioral evaluation](skills.md#behavioral-evaluation) describes the opt-in model tests. The [V4 recovery guide](baseline.md) documents the earlier checkpoint.
