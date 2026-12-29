# Start Marionette

Follow these steps in order. Launch the main chat first, then choose any optional connections you want to use.

If this checkout needs its Qwen-Agent dependencies installed, run `./scripts/native-linux/setup-agent.sh` once first. Full installation is covered in [setup](docs/setup.md).

## 1. Launch her — required

Open a terminal and run:

```bash
cd /home/phatkitty/Projects/Marionette
./scripts/native-linux/chat.sh
```

This starts her and opens three windows named **Connections and requests**, **Model processing**, and **Reasoning**. Main chat shows messages and answers. The [Reasoning window](docs/logs.md) streams local reasoning and tool summaries for both terminal and Discord turns. Choose the owner (initially **Phat**) or **Add new terminal profile** when prompted, then wait for **Ready** and the `>` prompt. Contact profiles persist between launches; see [identities](docs/contacts.md). You can now chat in this terminal.

The owner has [read-only web access](docs/web-access.md) in terminal and linked DMs. Try “Check whether you can reach the internet.” Public search terms and requested links go to external sites. For offline chat without the web tool, use `MARIONETTE_WEB=0 ./scripts/native-linux/chat.sh`.

## 2. Connect Discord — optional

As the terminal owner, check `/ddm` before connecting. General DMs default to **on**. Use `/ddm off` to restrict access to the owner and explicitly allowed users. See [DM rules](docs/discord.md).

Type `/startdiscord` and wait for **Discord ready**. Watch **Connections and requests** for background activity. Alternatively, run `./scripts/native-linux/discord.sh` in another terminal. Discord receives final answers only. Reasoning stays local and each sender has a separate history.

## Commands

- Use `/help` for the available commands, `/context` for context usage and `/clear` to clear this conversation’s active history.
- Owners can use `/status`, `/connections`, `/ddm`, `/cancel`, `/shutdown`, `/resetmemory`, `/resetskills` and `/resetall` in terminal or Discord.
- The terminal owner can also use `/startdiscord`, `/stopdiscord` and `/refreshsetup` to update the [setup datasheet](docs/setup-datasheet.md).

## Stop or start fresh

- **Disconnect Discord only:** use `/stopdiscord` or press Ctrl+C in the foreground Discord terminal. Main chat stays running.
- **Stop her:** type `/exit` in main chat, or press Ctrl+C. This also disconnects Discord. Press Enter in each diagnostic log window afterward to close it.
- **Owner resets** — `/resetmemory` clears personal memory, chats and logs but retains skills and their contents. `/resetskills` removes only personal skills and revisions. `/resetall` clears both. All preserve original skills, permanent IDs and owner mapping. The model stays loaded. See [reset details](docs/reset-memory.md).
- **Clear the conversation:** type `/clear` in that conversation. Each person can clear their own DM; terminal `/clear` affects only terminal history. Saved SQLite records remain. Every new main-chat launch also starts fresh model history; contact notes persist.

## First-time setup

If the model or runtime is missing, follow [local setup](docs/setup.md). Before the first Discord connection, follow [Discord setup](docs/discord.md). These are one-time steps, not required on every launch.

Future launchable features should be added below the required main-chat step, in dependency order, with their command and a clear required/optional label. Keep technical configuration in the component guides.

Conversations and diagnostics are saved in `data/conversations/marionette.sqlite3`. See [viewing and backups](docs/storage.md); no extra startup step is required.
