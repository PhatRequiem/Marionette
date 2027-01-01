# Discord DMs

An optional Discord bot runs on this computer and accepts one-to-one DMs from human users permitted by the DM rules. Server channels, group DMs, and bots are ignored before their content reaches the model or transcript. A memory reset stops pending answer chunks before the next send. Discord may still deliver a chunk already submitted. Failure of a separate length warning leaves a completed answer recorded as delivered. Only final model answers are sent to Discord; reasoning stays in local diagnostic logs. Short status/error notices may also be sent.

The model stays local. Discord is an external, proprietary service requiring an account, a bot application, and internet access. Your messages and final answers pass through Discord. Terminal chat remains available offline without Discord dependencies.

Only the linked owner can use the optional [Chromium browser](browser.md) in DMs. The main chat controls browser availability.

## One-time setup

The runtime/model must already be installed with `python scripts/native-linux/setup.py`. Use Python 3.13 or later for the pinned Discord dependencies. With an alternate data directory, export the same absolute `MARIONETTE_DATA_DIR` for setup, main chat and Discord. Substitute that directory for `data/` in the credential instructions. Install the optional Python dependencies:

```bash
cd /home/phatkitty/Projects/Marionette
./scripts/native-linux/setup-discord.sh
```

This uses [uv](https://docs.astral.sh/uv/getting-started/installation/) (already installed on the current computer), an isolated environment in `runtime/discord/`, and the pinned, hash-checked `discord-requirements.txt`. It does not alter system Python. Network access is needed for dependency installation.

1. Open the [Discord developer portal](https://discord.com/developers/applications), create an application, and open its **Bot** settings. Keep the bot private (Public Bot off).
2. Generate/reset its **bot token**. Store it only in `data/discord/.env`, never in chat, screenshots, or Git. The format is shown in `.env.example`; use plain values without quotes. Set `DISCORD_ALLOWED_USER_ID` to your numeric user ID (enable Developer Mode in Discord to copy it). Existing local configuration is preserved by setup.
3. Invite the bot to a private server you control, using the application's installation/OAuth2 link with the `bot` scope and no administrator permissions. This gives you a shared server from which to open the bot's profile and send it a DM. If needed, allow DMs from that server in Discord's privacy settings.
4. No privileged Message Content, Server Members, or Presence intent is needed: this client subscribes only to direct messages. It never answers in the server.

`DISCORD_ALLOWED_USER_ID` retains its legacy name for compatibility: it now identifies the owner account for identity linking, not an access allowlist. The local configuration still requires both `DISCORD_ALLOWED_USER_ID` and `DISCORD_BOT_TOKEN` and file permissions `600`. Missing or invalid configuration stops the Discord connection before login; the already running main chat is unaffected. To edit it:

```bash
nvim data/discord/.env
```

## Start and stop

Finish configuring the owner ID before launching [main chat](../STARTUP.md). If you added the configuration while chat was running, restart main chat so it can [link the owner](contacts.md#saved-mapping) before the first DM. The terminal owner can use `/startdiscord` and `/stopdiscord` without stopping chat. Background activity appears in **Connections and requests**. For foreground operation run `./scripts/native-linux/discord.sh` and press Ctrl+C to disconnect. Wait for **Discord ready** before messaging. Closing chat disconnects Discord. It does not connect automatically on startup.

## DM access

Use `/ddm` as owner in chat or Discord to inspect access. Rules persist in private `data/discord/access.json`. Missing rules default to open DMs. Invalid rules fail closed for non-owners.

- `/ddm off` admits the owner and explicitly allowed users. `/ddm on` admits everyone except blocked users.
- `/ddm allow <user>` and `/ddm block <user>` accept a numeric Discord ID or mention. These overrides survive general access changes. The owner keeps access.
- Admitted users can ask the model about shared setup and live status. [Message diagnostics](log-queries.md) are restricted to the current conversation and session.

## Conversations

- Each Discord sender and the terminal have separate histories, with the same per-conversation context budget and rollover preparation. Inputs take turns generating. Main chat displays the Discord label in cyan and numeric user ID in lavender, your text in neon green, and a light-pink answer heading with hot-pink answer text. Only final answers are sent back to Discord; local terminal messages are not forwarded there. The client includes source, sender ID, display name, and contact UUID in each model input; your configured Discord account maps to Phat independently of the selected terminal profile. See [identity mapping](contacts.md). New Discord senders receive their own saved UUID and contact notes; identities are never merged by name. Only that conversation’s messages and the current contact’s contact notes are supplied to the model. Linked terminal/Discord accounts share contact notes and a [temporary scratchpad](scratchpads.md). Their chat histories stay separate.
- Owners can use `/resetmemory` (keeps skills), `/resetskills` (keeps memory) or `/resetall` (both) while staying connected. See [reset behavior and limits](reset-memory.md).
- `/clear` clears only the sender’s originating conversation, not saved contact notes, logs, or Discord messages. Every DM sender may clear their own conversation.
- Only text is accepted. Attachments and stickers receive a short unsupported-input notice.
- Discord replies are sent once complete and split into chunks when needed. Mention notifications and link previews are suppressed. Markdown can span chunk boundaries.
- After a temporary disconnect, a successful Discord Gateway resume replays missed events. This differs from stopping the bot or reconnecting without a resumable session: the application does not fetch missed message history in those cases, so you may need to resend. In-process duplicate/older message events are ignored per DM channel, so activity in another channel does not discard a valid message. See [Discord's resume behavior](https://github.com/discord/discord-api-docs/blob/main/developers/events/gateway.mdx#resuming).
- A failed generation does not commit a new turn. A completed generation stays in that conversation’s history even if Discord disconnects or delivery fails. Delivery can be partial; no automatic resend occurs. Check the Discord log before retrying.

The main chat owns the model and conversation histories. A Unix socket at `data/session/chat.sock` lets the optional Discord process submit text and sender identity; it does not expose a new network port. Its directory is private to your OS account, and the socket is removed on normal shutdown. Locks prevent duplicate main sessions and duplicate Discord connections. The adapter contains no history storage or model-launch code. See [context policy](context.md).

### Following a DM through the code

1. [The Discord client](../src/marionette/interfaces/discord_bot.py) reads the private configuration, connects to Discord and watches the main chat socket. When the socket disappears or changes, it waits for the active reply to finish before disconnecting.
2. [Incoming message handling](../src/marionette/interfaces/discord_messages.py) checks access before reading a DM and again after it waits for earlier messages. It discards duplicates and messages queued before a memory reset. `/cancel` goes directly to main chat so it can interrupt a running turn.
3. The [local connection](../src/marionette/interfaces/connection.py) passes the request to the [terminal loop](../src/marionette/interfaces/terminal.py). The terminal handles [input and cancellation](../src/marionette/interfaces/terminal_input.py) while [rendering the reply](../src/marionette/interfaces/terminal_render.py) locally.
4. [Delivery](../src/marionette/interfaces/discord_delivery.py) splits the answer into Discord messages and checks the memory generation before each send. A shutdown acknowledgement can still be delivered after the socket closes. See [reset boundaries](reset-memory.md) for what happens to queued and in-flight messages.

## Local logs and verification

Main chat and Discord now share the main launch's SQLite session. Terminal output and Discord connection events are stored streams; server/model diagnostics use the existing recorder’s RAM and are saved at shutdown; structured conversation messages are recorded by main chat. Main chat displays labeled Discord exchanges. The separate Reasoning window shows local reasoning and tool summaries. Remote requests are queued for the main terminal thread and the input prompt returns afterward.

The Discord launcher reads `data/session/log-session.json` to use the same database even with a custom main-chat log directory. Disconnecting/reconnecting adds events to that session without creating text files. Its terminal displays readable message blocks: lavender IDs, green incoming text, light-pink answer headings with hot-pink answer text, light-blue timestamps, turquoise success events, peach timings, orange warnings, and bright-red errors. Diagnostic labels are white with colored values, and spacing separates identity, delivery, timing, and other fields. Pending sends are orange, confirmed parts turquoise, and failed parts red. It contains no model reasoning. An answer record confirms generation; the following delivery entry confirms sending. Credentials are never passed to the model or logged.

The Discord log adds these diagnostics without additional Discord permissions:

- Connection, disconnect, ready, and resumed events, with time disconnected when known.
- Sender ID, DM channel ID, and incoming message ID on each turn; outgoing message IDs on successful sends. IDs are stored as strings to preserve precision. `log_message_id` links the same message to main processing diagnostics, with explicit start/end markers for delivery; see [message log boundaries](logs.md#message-ids-and-section-boundaries).
- Discord's message creation time and local handler receipt time, recorded before waiting for the previous turn. `receipt_delay_ms` compares those clocks; it is not a precise network measurement and can be negative if clocks disagree.
- `adapter_queue_ms`: waiting behind another Discord turn. `main_queue_ms`: waiting for main chat to pick up the request. `processing_ms`: local handling, including token counting, any rollover wait, and generation. `local_response_ms`: the complete local request, including main queue and connection overhead. These overlap; do not add all of them together.
- `send_ms` for each part and the complete send, plus `total_ms` from local receipt through successful answer delivery. Discord library retries/rate-limit waits are included in send time.
- Chunk count, each successful part's ID, and the failed part/number of confirmed earlier parts on failure. A failed request may still have reached Discord; no automatic resend is added.
- Error class, HTTP status, and Discord error code when provided. Exception bodies, request headers, credentials, and raw network packets are not dumped.
- `heartbeat_ms` snapshots on ready/resume/disconnect and accepted incoming messages. This is Gateway heartbeat round-trip latency, not message delivery latency. Unavailable readings are `null`; there is no continuous heartbeat log spam.

Discord event payloads preserve timestamped names and JSON fields/records as original bytes in SQLite; server/model events use their own stream. The live view formats these without changing the saved evidence; see [log colors and reading saved logs](logs.md). Restart main chat and reconnect Discord after code updates so both processes use the same local request format. Reasoning stays in the local Reasoning window, diagnostic records and structured messages. It is excluded from main chat and the Discord log.

Credentials and logs are ignored by Git. Regenerate a token in Discord if it is ever exposed.

Run [offline verification](setup.md#verification) for the core and mocked transport suites. The same guide lists commands to run them separately.

Tests use synthetic messages and mock delivery, not Discord accounts. Live Discord login and phone delivery require your bot token and a manual DM check; passing local tests does not establish that Discord configuration is complete.

To update the optional dependency lock deliberately:

```bash
uv pip compile --python python --generate-hashes scripts/native-linux/discord-requirements.in -o scripts/native-linux/discord-requirements.txt
./scripts/native-linux/setup-discord.sh
```

Review changed packages and licenses and rerun both test suites when updating.

Conversation commands are checked by [command permissions](contacts.md#command-permissions): `/clear` targets only the resolved sender’s originating conversation.

The November 10, 2026 checks covered [open DMs before history separation](experiments/tool-coordination-2026-11.md#discord-before-history-separation) and then [separate histories with a 9 GiB cache](experiments/conversation-cache-2026-11-10.md). See the [current cache policy](context.md#ram-prompt-cache) for the active budget.
