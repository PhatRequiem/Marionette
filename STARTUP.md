# Start Marionette

## First-time setup

Run commands from the checkout root. For a new installation, follow [Linux setup](docs/setup.md) and run `python scripts/native-linux/setup.py`. This includes the agent environment. To rebuild only that environment, run `./scripts/native-linux/setup-agent.sh`.

Configure optional features **before starting main chat** so it can detect them.

- **Discord** — Follow [Discord setup](docs/discord.md#one-time-setup) to install the adapter and configure the owner ID and credentials locally. Restart main chat if you added the configuration while it was running.
- **Web research** — Follow [Chromium setup](docs/browser.md#setup-and-operation) and run `./scripts/native-linux/setup-browser.sh`. The owner can then request public web research. Set `MARIONETTE_BROWSER=off` before launch to disable it.

## Launch main chat

```bash
./scripts/native-linux/chat.sh
```

Choose a [terminal profile](docs/contacts.md) or **Add new terminal profile**. The initial owner is **Phat**. Wait for **Ready** and the `>` prompt.

Main chat shows messages and answers for both interfaces. Three [live views](docs/logs.md) open separately. **Connections and requests** shows activity, **Model processing** shows runtime details and **Reasoning** streams local reasoning and tool summaries.

## Connect Discord if needed

As the terminal owner, check `/ddm` before connecting. **General DMs default to on.** Use `/ddm off` to restrict access to the owner and explicitly allowed accounts. See [DM rules](docs/discord.md#dm-access).

Type `/startdiscord` in main chat to connect in the background. For foreground operation, run `./scripts/native-linux/discord.sh` in another terminal. Wait for **Discord ready**. Each sender has a separate conversation. Discord receives final answers, command responses and notices. Reasoning stays local.

## Commands

- Everyone can use `/help`, inspect context usage with `/context` and clear their own active history with `/clear`. Saved messages, notes and scratchpads remain.
- The owner can use `/status`, `/connections`, `/ddm`, `/cancel` and `/shutdown` from either interface. The terminal owner can also control Discord and run `/refreshsetup` to update the [private setup report](docs/setup-datasheet.md).
- **Owner resets run without confirmation.** Read [what each reset clears](docs/reset-memory.md) before using `/resetmemory`, `/resetskills` or `/resetall`. Successful resets keep the model loaded. If a memory reset is interrupted, follow [restart recovery](docs/reset-memory.md#interrupted-reset-recovery).

## Stop or start fresh

Use `/stopdiscord` in the owner terminal or press Ctrl+C in the foreground Discord terminal to disconnect Discord alone.

To stop everything, type `/exit` in main chat or press Ctrl+C there. Allow the recorder to finish saving. Press Enter in each diagnostic window afterward to close it.

The next launch starts with fresh active histories. [SQLite](docs/storage.md) keeps saved conversations. Marionette automatically receives her own [scratchpad](docs/scratchpads.md) and the current contact’s pad when they have content. Routine diagnostics stay in [recorder RAM](docs/log-retention.md) until orderly shutdown. A forced kill or crash can lose unsaved diagnostics.
