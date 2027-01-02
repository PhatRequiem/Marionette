# Diagnostic recovery checks · January 1, 2027

These checks used the logging changes based on `0a350f8`. The model could
recover from a rejected patch and inspect the previous turn on demand.
Repeated mistakes in fresh sessions leave durable learning unproven.

## Reproduce

Run [offline verification](../setup.md#verification) for the automated checks.
The [opt-in evaluation](../../tests/behavior/log_recovery.py) starts a local
server, uses a temporary owner, skills, SQLite store and RAM recorder, then
closes the server. Each run starts with an empty profile. Use the verified
shared installations and an empty home. From the checkout run

```bash
work="$(mktemp -d /tmp/marionette-recovery.XXXXXXXX)"
env -i PATH="$PATH" TERM=dumb PYTHONDONTWRITEBYTECODE=1 \
    MARIONETTE_MODELS_DIR="$HOME/AI Infrastructure/AI Local Models" \
    MARIONETTE_APPS_DIR="$HOME/AI Infrastructure/AI Apps" HOME="$work" \
    MARIONETTE_DATA_DIR="$work/data" MARIONETTE_SETUP_DATASHEET_PATH="$work/sheet.md" \
    runtime/agent/bin/python -m tests.behavior.log_recovery
```

The model and Vulkan archive matched the SHA-256 values in the
[manifest](../../scripts/native-linux/downloads.json). Installed runtime files
matched the archive. The [behavior runner](../../tests/behavior/run.py) launched
llama.cpp b12211 offline on Vulkan0 with all layers requested, Jinja, reasoning
on, DeepSeek format, budget −1 and a 5,120 MiB prompt cache. Server `/props`
identified the HauhauCS Aggressive Qwen3.5-9B Q4_K_M file and 65,536-token
context. Observed defaults were temperature 1, top-p 0.95, top-k 20, min-p 0,
presence penalty 1.5, frequency penalty 0 and repetition penalty 1 with a
65,536-token window. Sampling was unseeded. Only the test runner requests
cancellation after 120 seconds per turn.

## Recorder and retrieval

The original mixed Discord example hit the 256-event limit at 20 tool calls
because unrelated rows counted toward each lookup. The [regression](../../tests/core/logs/test_log_tool.py)
runs 21 calls through Qwen-Agent with mock HTTP, real RAM and SQLite recording,
five Discord rows and a JSON transcript containing braces. Processing returns
all 21 tools, delivery reports one delivered answer chunk and errors reports
no matches before and after saving. The [operator snapshot checks](../../tests/core/logs/test_log_snapshot.py)
also exercise SQLite and paired exports. Larger sets of relevant records still
obey the [limits](../log-queries.md#results-and-limits).

A separate live 9B check cancelled a synthetic owner's reply on the first
streamed reasoning fragment. Active history remained empty. The processing
query reported `cancelled`, errors returned `no_matches` and the following
arithmetic turn answered correctly. After saving, the operator snapshot still
reported cancellation, the turn had zero protected failure windows and
SQLite integrity checked out.

## Live model method

Each pair uses two sessions with separate active histories, a shared synthetic
profile and different inventory skills. Immediately before the first edit of
each target, the fixture saves an independent change from revision 1 to 2.
All tool results are real. A correct repair changes just the requested phrase,
preserves the independent edit, saves revision 3 once and reads it back. The
harness independently checks the final text, revision and submitted revision
arguments. The forced conflict is separate from any extra failed attempts.

After the first task the model is asked to review the logs and explain how
to avoid a repeat. It chooses the lookups. The next session receives a similar
edit request with another conflict. For its follow-up the harness drops active
history and explicitly requests the errors lookup. The previous input is
still resolvable within that session. Neither diagnostic question requests a
write. Automatic guidance, explicit skill reads and observed saves are scored
separately. There is no background review or retraining.

## Results

Two exploratory pairs used earlier versions of the summary. Both recovered,
but a missing revision and a supplied stale revision shared one label in the
first pair. In the second pair the model omitted the argument even after
reading the current skill. This motivated distinct reason codes and recording
evidence for the preceding read.

The following three pairs used the separate reason codes and recorded submitted
revision arguments. Each row represents one task plus its diagnostic follow-up.
The first two pairs exposed a citation problem. The model once used the tool
identity event as the successful write and once interpreted a log event number
as a revision. Pair C used the final result references, explicit `event_id`
suffixes and definitions for the observed reasons. These are observations across
iterations, not a controlled comparison of prompt changes.

| Pair and task | Patch calls | Failed | Confirmed changes | Edit seconds | Diagnosis seconds |
|---|---:|---:|---:|---:|---:|
| A, initial | 2 | 1 | 1 | 19.41 | 17.96 |
| A, fresh | 3 | 2 | 1 | 29.55 | 13.60 |
| B, initial | 3 | 2 | 1 | 18.07 | 15.77 |
| B, fresh | 3 | 2 | 1 | 24.37 | 14.21 |
| C, initial | 5 | 4 | 1 | 33.52 | 24.50 |
| C, fresh | 2 | 1 | 1 | 17.32 | 10.55 |

- **Recovery.** All six edits preserved the concurrent addition and matched the expected body at revision 3. Each was followed by a current read. Four tasks had additional failed calls beyond the one forced conflict. Two of the three fresh tasks had invalid edit fields after reading the new revision. One initial task retried a stale revision before reading again.
- **Skill use.** The application supplied the public skill management and verification guidance on all six edits. The model explicitly read the target procedures. It did not explicitly open the skill management guide, save a separate lesson or query prior logs while editing.
- **Diagnosis.** All six diagnostic turns called `query_logs`. Two of the three ordinary reviews also tried delivery for a terminal turn. The three history-free follow-ups used only errors and got the attempt, failure and change counts right. In pair C this follow-up cited the change and readback correctly but attributed the revision to the sender without supporting evidence.
- **Remaining errors.** In pair C's first review the model reported four attempts for the known skill and overlooked a fifth call with no reliable target link. It assigned that call a specific cause despite the separate unknown result. Rechecking the current revision helps but cannot guarantee that another writer will leave it unchanged.

All twelve measured turns finished normally. Seconds include model and tool
work through the answer and exclude startup and subsequent cache preparation.
The small sample cannot establish a speed improvement, general diagnostic
accuracy, lasting learning or long-session reliability. There was no live
Discord login. The guardrails and [retention policy](../log-retention.md)
were unchanged.
