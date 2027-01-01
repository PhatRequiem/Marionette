"""Discord transcripts, redacted event logs and generation-checked outbound messages."""
from collections.abc import Iterator
import datetime
import json
from pathlib import Path
import time

import discord

from marionette.persistence import reset_boundary


def log(message: str, **fields) -> None:
    details = ' ' + json.dumps(fields, ensure_ascii=False, allow_nan=False) if fields else ''
    print(f'{datetime.datetime.now().astimezone().isoformat()} {message}{details}', flush=True)


def elapsed(start: float) -> float:
    return round((time.monotonic() - start) * 1000, 2)


def error_fields(error: BaseException | None) -> dict:
    # Numeric codes only: exception text/headers may include credentials or payloads.
    fields = {'error_type': type(error).__name__}
    for name in ('status', 'code'):
        value = getattr(error, name, None)
        if isinstance(value, int):
            fields['http_status' if name == 'status' else 'discord_code'] = value
    return fields


def chunks(text: str, limit: int = 1900) -> Iterator[str]:
    """Respect Discord's message size even for characters using two UTF-16 units."""
    part, size = [], 0
    for char in text:
        width = len(char.encode('utf-16-le')) // 2
        if size + width > limit:
            yield ''.join(part)
            part, size = [], 0
        part.append(char)
        size += width
    if part:
        yield ''.join(part)


def transcript(role: str, content: str, message_id: str, **fields) -> None:
    print(json.dumps({'time': datetime.datetime.now().astimezone().isoformat(),
                      'message_id': str(message_id), 'role': role, 'content': content, **fields},
                     ensure_ascii=False), flush=True)


async def send_parts(address: Path | str, channel: discord.DMChannel, text: str,
                     context: dict[str, str], *, generation: str | None, kind: str = 'answer') -> bool:
    """Stop at a reset boundary. A shutdown acknowledgement can outlive the session socket."""
    parts = list(chunks(text))
    started = time.monotonic()
    log('Discord send started.', **context, kind=kind, chunk_count=len(parts))
    for index, part in enumerate(parts, 1):
        # A terminal reset can occur while awaiting the previous chunk.
        if generation is not None and generation != reset_boundary.current_generation(address):
            return False
        part_start = time.monotonic()
        try:
            sent = await channel.send(part, suppress_embeds=True,
                                      allowed_mentions=discord.AllowedMentions.none())
        except (OSError, discord.HTTPException) as error:
            log('Discord chunk failed.', **context, kind=kind, chunk=index,
                chunk_count=len(parts), confirmed_chunks=index - 1,
                send_ms=elapsed(part_start), **error_fields(error))
            raise
        log('Discord chunk sent.', **context, kind=kind, chunk=index, chunk_count=len(parts),
            outgoing_message_id=str(sent.id), send_ms=elapsed(part_start))
    log('Discord send completed.', **context, kind=kind, chunk_count=len(parts),
        send_ms=elapsed(started))
    return True
