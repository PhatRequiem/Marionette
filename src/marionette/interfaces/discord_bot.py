"""Discord configuration, gateway events and the lifetime of the main chat connection."""
import asyncio
import math
from pathlib import Path
import signal
import sys
import time

import discord

from marionette.interfaces import discord_delivery, discord_messages, operator_status
from marionette.interfaces.discord_access import DiscordAccess
from marionette.interfaces.discord_delivery import (
    chunks as chunks, elapsed, error_fields, log, transcript as transcript,
)
from marionette.paths import data_dir

DATA = data_dir().resolve()
ADDRESS = DATA / 'session/chat.sock'


def read_config(path: Path) -> tuple[int, str]:
    values = {}
    try:
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith('#'):
                key, separator, value = line.partition('=')
                if not separator or key not in ('DISCORD_ALLOWED_USER_ID', 'DISCORD_BOT_TOKEN'):
                    raise ValueError('Invalid Discord configuration line; use .env.example.')
                values[key] = value.strip()
    except FileNotFoundError:
        raise ValueError('Create data/discord/.env using .env.example; see the Discord guide.') from None
    owner = values.get('DISCORD_ALLOWED_USER_ID', '')
    token = values.get('DISCORD_BOT_TOKEN', '')
    if not owner.isascii() or not owner.isdecimal() or not 0 < int(owner) < 2**64 or not token:
        raise ValueError('Fill in DISCORD_ALLOWED_USER_ID and DISCORD_BOT_TOKEN in data/discord/.env.')
    if any(char.isspace() for char in token) or token.startswith(('"', "'")):
        raise ValueError('Enter the bot token without quotes or spaces.')
    if path.stat().st_mode & 0o077:
        raise ValueError('Discord credentials must be private: chmod 600 data/discord/.env')
    return int(owner), token


class DMChat(discord.Client):
    def __init__(self, address: Path | str, owner: int):
        intents = discord.Intents.none()
        intents.dm_messages = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none(),
                         max_messages=None)
        self.address, self.owner = address, owner
        self.access = DiscordAccess(Path(address).parent.parent)
        self.turn_lock = asyncio.Lock()
        self.last_message_ids: dict[int, int] = {}
        self.disconnected_at = None

    def heartbeat_ms(self) -> float | None:
        return round(self.latency * 1000, 2) if math.isfinite(self.latency) else None

    async def on_connect(self):
        log('Discord transport connected; awaiting ready/resume.')

    async def on_disconnect(self):
        if self.disconnected_at is None:
            self.disconnected_at = time.monotonic()
        log('Discord disconnected.', heartbeat_ms=self.heartbeat_ms())

    def connection_ready(self, event):
        log(event, heartbeat_ms=self.heartbeat_ms(),
            downtime_ms=elapsed(self.disconnected_at) if self.disconnected_at is not None else None)
        self.disconnected_at = None

    async def on_resumed(self):
        self.connection_ready('Discord session resumed.')

    async def on_ready(self):
        self.connection_ready('Discord ready; accepting human one-to-one DMs; histories are separate.')
        print('Discord ready. Send the bot a DM. Ctrl+C disconnects Discord; main chat keeps running.', flush=True)

    async def on_error(self, event, *args, **kwargs):
        log('Discord event failed.', event=event, **error_fields(sys.exception()))

    async def send_parts(self, channel: discord.DMChannel, text: str, context: dict[str, str],
                         *, generation: str | None, kind: str = 'answer') -> bool:
        return await discord_delivery.send_parts(
            self.address, channel, text, context, generation=generation, kind=kind
        )

    async def on_message(self, message: discord.Message) -> None:
        await discord_messages.handle_message(self, message)


async def _watch_session(bot: DMChat, address: Path, identity: int) -> None:
    while True:
        await asyncio.sleep(1)
        try:
            if address.stat().st_ino == identity:
                continue
        except FileNotFoundError:
            pass
        log('Main chat ended. Disconnecting Discord.')
        # Let the active reply, including the shutdown acknowledgement, finish.
        async with bot.turn_lock:
            await bot.close()
        return


async def _serve(address: Path, identity: int, owner: int, token: str) -> None:
    async with DMChat(address, owner) as bot:
        status_server = await operator_status.start(bot, address)
        await asyncio.to_thread(operator_status.notify_setup, address)
        watcher = asyncio.create_task(_watch_session(bot, address, identity))
        try:
            await bot.start(token)
        finally:
            status_server.close()
            await status_server.wait_closed()
            await asyncio.to_thread(operator_status.notify_setup, address)
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)


def main() -> int:
    owner, token = read_config(DATA / 'discord/.env')
    if sys.argv[1:] == ['--check-config']:
        return 0

    asyncio.run(_serve(ADDRESS, ADDRESS.stat().st_ino, owner, token))
    log('Discord session stopped.')
    return 0


def cli():
    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        log('Discord session stopped.')
    except (OSError, ValueError, RuntimeError, discord.DiscordException) as error:
        # Never print the credential or HTTP request headers.
        if isinstance(error, ValueError):
            print(str(error), file=sys.stderr)
        else:
            log('Discord startup failed; check configuration and connection.', **error_fields(error))
        raise SystemExit(1)
