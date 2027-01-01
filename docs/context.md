# Context rollover and preparation

`src/marionette/session.py` owns one pinned `llama-server` on a temporary loopback port. Startup still checks the loaded context capacity against `/props`. Startup refreshes the [setup datasheet](setup-datasheet.md). The prompt includes query instructions so the model can request facts on demand. The [soul](soul.md) and editable profile name start blank. Once filled, they supply system context, prepared at startup and refreshed before each ordinary turn. Runtime configuration remains visible in the diagnostic logs.

Reasoning is enabled in the request template and server, with `deepseek` parsing to separate reasoning from final content. Reasoning and the answer share the 32,768-token generation allowance. This applies equally to social and task requests. A long reasoning passage can exhaust that allowance before producing a final answer. The [Reasoning window](logs.md) shows the stream locally. Main chat displays the answer in pink, buffered until final when tools are enabled. Only the final answer enters active history alongside the user message.

## Conversation routing

1. The [terminal](../src/marionette/interfaces/terminal.py) and the main chat’s Discord queue each parse incoming text once. The queued DM carries its sender and memory generation so the terminal can discard stale input before display. Terminal help and exit stay local. An owner can send `/cancel` during generation without waiting for the turn lock.
2. [Conversation](../src/marionette/chat/conversation.py) takes the lock and joins the previous preparation worker before changing histories or tools. [Turn](../src/marionette/chat/turn.py) checks admission, resolves the sender and selects the history. Help needs no profile registration.
3. For a command, [commands.py](../src/marionette/chat/commands.py) checks [permissions](../src/marionette/chat/permissions.py) and runs the handler. To add a shared command, implement its handler and add one entry to `COMMANDS`. That entry controls recognition, arguments, help, owner and interface restrictions, and setup refresh. The [routing tests](../tests/core/test_command_routing.py) exercise both interfaces with a temporary command.
4. For ordinary input, [binding.py](../src/marionette/tools/binding.py) prepares the sender’s tools and memory. [Context](../src/marionette/chat/context.py) fits a copy of the history using exact token counts from [inference](../src/marionette/model/inference.py). [Qwen-Agent coordination](qwen-agent.md) handles model requests and tool calls with automatic trimming disabled. The turn saves the answer and commits the exchange before the conversation starts background preparation.

Histories live in memory under `terminal:<selected-contact-uuid>` and `discord:<sender-account-id>`. Human one-to-one Discord DMs have one sender per conversation, so the account ID is sufficient; group/server chat remains unsupported. The same contact's terminal and Discord histories are separate, while their saved contact notes and [session scratchpad](scratchpads.md) are shared. New histories start empty, and restarting main chat clears all histories. Logs are retained but never replayed into context.

Ordinary task requests receive the shared self system prompt plus its own history, current sender metadata (including `conversation_id`), current contact notes and any nonempty scratchpad for this contact. Only the current turn includes the scratchpad snapshot, clock, selected skill excerpts and any matching owner skill names. The main terminal is an operator view of **all** exchanges; it is not itself the model's combined history. Source/sender labels distinguish terminal and Discord activity. `/clear` is allowed only for the resolved sender's originating conversation, including non-owner DMs, and does not delete contact notes or logs.

One server slot handles generation, tool follow-ups, and preparation sequentially. On switching, llama.cpp may save outgoing processed state into RAM and restore a useful token-prefix match. A miss rebuilds the needed context from that conversation's text. Cache eviction does not delete its message history. No custom cache files, conversation-count cap, or separate model instances are added. Message histories are retained until clear/restart; their aggregate Python memory is not bounded by the server's cache budget.

## RAM prompt cache

The launcher sets `--cache-ram 5120`: a **5 GiB (5,120 MiB) system-RAM prompt-cache budget**, with one active inference slot. This is a cache budget, not reserved RAM, a total-process memory limit, or three guaranteed conversation slots. Cached states can include checkpoints; llama.cpp chooses reusable entries by token-prefix matching and evicts entries when needed. The active GPU context and model use VRAM separately.

This setting takes effect on the next main-chat launch. The RAM cache is an optimization independent of the separate message histories. The reduced budget can retain fewer processed conversation states; switching may require rebuilding context more often. It does not reduce the context window or delete conversation history. Verify the startup diagnostic reports `prompt cache is enabled, size limit: 5120 MiB` after restarting. Background preparation and the existing token allowances are unchanged.

## Between-turn preparation

The `/context` command rebinds the sender’s tools and refreshes the shared soul before counting retained history and an empty next-user template. This also works on a fresh conversation. New input, notes, scratchpads and metadata consume additional tokens. The count does not create contact notes or generate a reply.

The total context is 65,536 tokens. The client reserves 2,048 tokens for the next input and 32,768 for reasoning and its answer, inside that total. With the full input allowance, retained history and formatting must fit below 30,720 tokens. Smaller contexts use one eighth of capacity for the input allowance and one half for replies, capped at 2,048 and 32,768 respectively.

After each successful reply, one worker checks the formatted history plus the next-turn formatting. If the allowances would no longer fit, it removes oldest complete user/reply pairs until the history uses at most 75% of capacity and both allowances fit with one spare token. It then processes the retained prefix through `/completion` with `n_predict: 0` and prompt caching enabled. No preparation reply is added to history or printed.

The prefix is produced using the native chat template with a temporary next-user marker. Only the text before that marker is tokenized and prepared; the marker never goes to inference. The final boundary token is left for the actual input to avoid token merging differences. This also ensures Qwen treats the last assistant reply as historical, matching the next real request.

Input remains available during preparation. Before submitting the next message, the client waits for its worker if necessary, then commits the prepared history to the conversation that started it, before switching the active conversation or contact-notes tool. There is only one inference request at a time. Preparation errors retain the original history and are logged; the next request can fall back to ordinary trimming. `/clear` waits for preparation and discards only the originating conversation’s history. Exit shuts down the owned server, including pending preparation.

## Per-message safety and limitations

Each retained user message carries [sender metadata](contacts.md) as part of its user-role content, counted within the existing budget. Metadata stays with that exchange and is removed with it during rollover; there is no separate identity context window.

Every actual input is formatted with `/apply-template` and counted with `/tokenize`, including special tokens. If the message exceeds the reserved input space, it is still accepted when it fits: oldest complete exchanges are removed as needed to leave the reply allowance and one spare token. A message that cannot fit by itself is rejected without truncation. Failed streams do not add partial replies or the failed input to history.

The allowances are capacity planning, not separate model windows or hard input-length limits. Preparation moves work into reading/typing time; it does not eliminate processing. Rapid submission or an unusually long message can still cause a pause. Between turns, rollover omits old messages. Within a tool turn, the [coordinator](qwen-agent.md) can condense earlier tool results to keep working. This is lossy and temporary. Logs are never reloaded as memory and the model has no general file-reading tools. The current sender’s [contact notes](contact-notes.md) are supplied afresh in each user-message metadata block and count toward this same budget; rollover does not delete their saved file.

## Logs and checks

The optional [Discord transport](discord.md) attaches to the running conversation and shares this policy, with reasoning kept local and final answers delivered by DM.

Each launch records a SQLite session with conversation messages, terminal output, server/model diagnostics, and optional Discord events. These saved records are not automatically restored as model context. See [logs](logs.md) for formats and colors. The server and model windows retain timestamps and shared event numbers. They record preparation start/completion, removed exchanges, cache timings, input-time fallback, and any wait after input. Preparation notices stay out of the chat display.

Run `runtime/agent/bin/python -m unittest discover -s tests/core -v`. Tests use synthetic conversations and loopback sockets. GPU verification must also check cache reuse after preparation; a successful preparation request alone does not prove the next reply avoids reprocessing.

Verified on the pinned runtime and RX 7900 XT at 65,536 tokens; earlier checks used 1,024, 8,192, and 16,384 tokens. See [historical Q4 GPU preparation results](experiments/idle-rollover.md). Q4_K_M is selected again for infrastructure testing; see [current loading and generation verification](experiments/q4-return.md). This switch does not change rollover policy.

## Separate-conversation verification

See [the November 10 cache-switch experiment](experiments/conversation-cache-2026-11-10.md): 66 core and 12 mocked Discord checks pass. A real GPU run retained three 60,000-token cached contexts with one active slot under the previous 9 GiB budget; cached returns took 0.80–1.22 seconds versus 25.5–26.3 seconds initially. Those results used the previous budget, not the current 5 GiB setting; they are synthetic cache timings, not promised full-response latency. Separate linked terminal/Discord histories were also checked with real generation.
