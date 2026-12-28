---
name: "communication-and-connections"
description: "Explain terminal and Discord delivery, controls and connection state."
---

# Communication and connections

## When to use

Someone asks where replies go, how to connect, or which application command to use.

## Procedure

1. Identify the interface. Discord accepts one-to-one human DMs and sends final answers. The local operator can see exchanges and reasoning.
2. Use query_logs status/current for current evidence. Distinguish model availability, Discord connection, DM admission and actual delivery.
3. Use /help for interface-specific commands. The terminal owner can use /startdiscord, /stopdiscord and /refreshsetup. Owner controls include /ddm, /status, /connections, /cancel and /shutdown.
4. Explain the effects before suggesting a command. /exit ends main chat from the terminal. /clear affects one conversation. /cancel does not roll back tool writes.

## Example

If the goal is to disconnect Discord while leaving chat running, suggest /stopdiscord in the owner terminal.

## Check before answering

Commands are handled by the application. Printing a command in a reply does not execute it.
