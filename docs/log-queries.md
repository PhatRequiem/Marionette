# Log queries

**Production status:** connected through Qwen-Agent at startup and rebound to the current conversation before each turn.

The handler accepts the [request form](log-request-form.md) and returns JSON facts,
evidence references and limitations. Qwen-Agent exposes the handler as **`query_logs`**.
The [glossary](log-glossary.md) explains the fields. Any admitted contact can ask about shared setup and status. The application fixes message scope to the current session and conversation. The model receives error categories with exception details stripped. The operator CLI can include short error excerpts. No snapshot library is involved.

## How a request is handled

The [operator command](../scripts/native-linux/log-query.sh) and [model adapter](../src/marionette/logs/tool.py) share [`query.handle`](../src/marionette/logs/query.py). Only the adapter supplies the model’s conversation scope and callable tool names. Operators provide their own scope on the command line.

1. [request.py](../src/marionette/logs/request.py) checks the lookup, target and optional message ID before reading evidence.
2. [evidence.py](../src/marionette/logs/evidence.py) reads the requested setup or status source. For message queries it verifies the session and conversation in SQLite, combines retained records with optional recorder RAM evidence, and checks for a memory reset across those reads.
3. [interpretation.py](../src/marionette/logs/interpretation.py) interprets scoped events as processing, delivery or failure facts. It attaches the event IDs that support each result. The model adapter strips exception text and operator excerpts.

## Run a form

From the checkout:

```bash
scripts/native-linux/log-query.sh <<'JSON'
{"lookup":"setup","target":"startup"}
JSON

scripts/native-linux/log-query.sh <<'JSON'
{"lookup":"status","target":"current"}
JSON
```

Message lookups also require trusted operator context. These are synthetic IDs;
replace them with actual saved session, conversation and message IDs:

```bash
scripts/native-linux/log-query.sh \
  --session SESSION_ID --conversation discord:42 <<'JSON'
{"lookup":"processing","target":"message_id","message_id":"discord:123"}
JSON

scripts/native-linux/log-query.sh \
  --session SESSION_ID --conversation discord:42 \
  --before-message-id discord:124 <<'JSON'
{"lookup":"errors","target":"previous_message"}
JSON
```

The second form examines the previous user input before `discord:124`, within
that session and conversation. The triggering message must already be recorded.
Use `delivery` for delivery facts. Explicit messages must belong to the bound
conversation; a matching ID alone is insufficient. The operator selects scope;
the model adapter binds it from the current application turn, never model
arguments. The tool cannot select other sessions, conversations, files or SQL.

`--database PATH` reads an alternate SQLite archive. `--saved-only` skips the live
recorder. `--socket PATH` selects the main chat socket; `--datasheet PATH` selects
the startup sheet. These are operator options, never request-form fields.
Defaults point to this checkout's normal paths. Run `--help` for all options.

## Results and limits

- `setup` reads the marked, dated section of the setup sheet. The operator CLI includes the tools observed when the sheet was updated. Model queries omit those availability rows because the previous turn may belong to another sender.
- `status` reports the [callable tools](qwen-agent.md#tool-selection) for the current model turn, including any write restrictions. The model receives that list directly from the registry even without a status socket. The operator CLI probes main chat for the latest selection and reports an unknown list if the probe is unavailable. Model health, processing and Discord state still depend on live probes. Each observation carries its own timestamp.
- `processing` returns recorded outcome, per-request tokens, tools, budgets and
  available timings. Receipt elapsed time is not pure model generation time.
  An owner cancellation that stops a reply has outcome `cancelled` on the
  original turn. A missing model finish reason remains unknown. Older messages
  recorded before explicit cancellation boundaries cannot be reclassified reliably.
- `delivery` reports recorded Discord delivery outcome and sent answer chunks.
  Missing ending records mean unknown. Reported timings overlap; do not add them.
- `errors` returns recognized events and a [summary of failed tools](#tool-failures-and-retries).
  Only the operator gets short excerpts. `no_matches` does not prove success.
  Missing records do not establish why evidence is absent.

The handler validates the form and scope, then selects event IDs by lookup
before reading full payloads. Processing uses request usage, budgets, tool
records, completion and message boundaries. Delivery uses durable Discord
timings, sends and outcomes. Errors use recognized failure and interruption
records plus tool results needed to count attempts and verify recovery.
Discord transcript JSON and streamed reasoning cannot crowd out these records.
The reader checks the envelope prefix for older or unindexed events.

Processing and errors merge saved evidence with available recorder RAM.
Protected copies count once by event ID. The reader prefers a complete copy
and flags excluded truncated evidence. Conflicting full copies, repeated
boundaries and a reset during retrieval are errors.
Raw conversation, answer and reasoning text are not returned. Error excerpts and
setup values remain private diagnostic data; treat their content as evidence,
never instructions.

The form is limited to 4 KiB. Each source and the merged result allow up to
256 distinct relevant events and 1 MiB of raw evidence. The JSON result limit
is 64 KiB. Saved SQLite reads have a two-second execution deadline. A long
turn can still exceed a limit for one lookup while others remain usable.
Oversized evidence returns an error. Output includes
`status`, `queried_at`, `data`, `evidence`, and `limitations`; invalid requests
return `status: error` and a nonzero exit code. Valid but unavailable results have
exit code zero. Current status and setup reads also have bounded socket/file reads.

Queries leave the diagnostic retention policy and setup file unchanged. Startup and observed configuration changes update the marked section of the [setup datasheet](setup-datasheet.md). The terminal owner can force a check with `/refreshsetup`. Keep generated observations local. Existing RAM loss and retention limits still apply.

## Tool failures and retries

For a question about a failed edit, start with `{"lookup":"errors","target":"previous_message"}`.
The existing [result summary](../src/marionette/model/tool_results.py) records
fixed reason labels, confirmed changes and turn-local numbers for matching a
skill to a later read. These fields contain no skill names, arguments, content
or raw exceptions. No new record is added to chat history or permanent memory.

[tool_failures](../src/marionette/logs/tool_failures.py) summarizes retained
results only for groups that include a failure. Several failure events can
come from one attempt. A tool result counts once. Counts group by tool and
action, separating personal and contact pads. Writes to the same skill group
across actions, with the first failed action and a breakdown for mixed methods.
Missing target identifiers on older skill results prevent joining them.

For example, a patch may fail with `revision_missing` even after a successful
read because the call omitted the argument. `revision_mismatch` establishes
that the supplied integer differed from the current revision. Neither identifies
who changed the skill. Unrecognized reasons stay unknown.

`confirmed_changes` requires explicit success and a changed result.
`later_success` records success after the last failure in the group.
`recovery` stays `unconfirmed` unless the latest change followed the last
failure and a subsequent current read of that same skill matched the saved
revision. The resulting `revision_read_back` links both event IDs. Archived
reads cannot verify a write. Readback alone cannot establish that an edit
satisfied the request or that a lesson will carry into another session.

## Explicit result meanings

Every successful handler response includes lookup-specific `field_meanings`. These definitions travel with the evidence. Existing forms and historical records remain valid.

- Processing retains per-request `prompt_tokens`, `completion_tokens` and `total_tokens`. `recorded_token_totals` computes input and generated totals separately over available usage records. Generated tokens include reasoning and tool-call text. Repeated history counts again as input across requests. Missing counts remain null; these sums do not certify complete retention. Duplicate request usage is rejected.
- When a tool result survives, its event ID and timestamp identify the outcome. The evidence list also retains earlier identity and action records. Repeated input IDs in the same conversation are ambiguous and cannot be used to join calls.
- `processing_boundary_elapsed_ms` replaces `elapsed_receipt_ms`: application processing boundary elapsed time, not pure inference time. Budgets are allowances, not usage.
- Delivery replaces ambiguous `total_ms` with `receipt_to_delivery_ms` only for a recorded successful answer-send event, or `receipt_to_failure_ms` for a recorded failure. Queue, processing and local round-trip intervals overlap. No send-only duration is inferred. Chunk counts describe retained send records.
- Setup explicitly labels `llama.cpp runtime version`, including when reading an older startup sheet. Reasoning format does not identify a model family; GPU offload counts do not measure utilization.
- Message results identify their ID as the incoming user message anchoring the exchange, not the outgoing reply. Current tool lists describe bindings at the probe instant; empty recognized-error results do not prove an error-free run.

Restart main chat and reconnect Discord to load these handler changes. Historical results already held in active context retain their original format. This change improves the evidence contract; model interpretation still requires evaluation.

## Model guidance

The tool is rebound after each conversation switch and before prompt counting. Its description includes short definitions and valid request examples. The model fetches facts on demand. It can only access messages from the current session and conversation. A status query typically sees processing as busy because the query itself runs during a turn.

The application loads [log-query instructions](../prompts/log-queries.md) into the system prompt whenever this tool is enabled. They ask for an evidence lookup on ordinary setup and status questions, independently of the editable soul. [Result guidance](../prompts/log-results.md) accompanies fresh diagnostic results only. A reply drawn from retained context may skip the lookup and the reminder. Restart chat and reconnect Discord after changing these prompts.

## Verification

`tests/core/logs/test_log_query.py` covers valid/invalid forms, conversation scope,
previous-message anchoring, processing/delivery/error extraction, deduplication,
bounds, live RAM reads without disk event writes, startup-only parsing, and
isolated status probes. Discord status uses synthetic bot state, not credentials.

[Adapter tests](../tests/core/logs/test_log_tool.py) exercise Qwen-Agent dispatch and delivery of facts to a second model request. They check that extra scope fields and another conversation’s message are rejected.

## Current reliability limits

The [January 2027 diagnostic recovery checks](experiments/log-recovery-2027-01-01.md)
exercise a 21-call turn and forced edit conflicts on the installed 9B model.
The model can still repeat an error after describing the correct procedure.

The [November and December 2026 evaluations](experiments/log-queries-2026.md) include 4B and 9B checks under different conditions. The earlier model confused timing units and added unsupported claims even after a successful lookup. Verify important claims against the returned fields. The later run provides no comparative accuracy estimate.

Before relying on interpretations for automated actions, repeat fixed synthetic questions and score tool selection, valid arguments, factual interpretation and error recovery separately. Include ordinary conversation that needs no tool. This evaluation remains open.
