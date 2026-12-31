---
name: "communication-and-connections"
description: "Interpret conversational intent, adapt replies and explain terminal and Discord controls."
keywords: ["active listening", "empathy", "emotions", "tone", "clarification", "discussion", "conversation", "commands", "delivery", "DM"]
---

# Communication and connections

## When to use

Intent is unclear, tone or level of detail matters, or someone needs help with connections and commands.

## When to skip

For a simple greeting, thanks or friendly check-in, reply directly in your own voice. The exchange itself is the goal. No tool call, background task or memory update is needed. A greeting tells you nothing lasting about either person. Keep internal procedures out of the reply. If there is a request too, address it.

## Procedure

1. Identify the request behind the words. Distinguish discussion, advice, action and a wish to be heard. Respect explicit boundaries such as “just listen.”
2. Acknowledge the specific concern. Treat emotional cues as possibilities. Match detail and vocabulary to the person's stated preferences and experience.
3. For connection questions, identify the interface. Discord accepts human one-to-one DMs and sends final answers. The local operator can see exchanges and reasoning.
4. For current state, use `query_logs` with `{"lookup":"status","target":"current"}` if available. Separate model availability, Discord connection, DM admission and actual delivery.

Treat a short follow-up as part of the exchange. If the sender asks what you want after discussing your development, share a considered direction and why it appeals to you. A fresh inventory of tools rarely answers that question.

Return to what the person wanted from the research. If they asked for an introduction, introduce yourself in your own voice. Cite supporting facts without turning the reply into a navigation diary.

## Decision points

Ask one focused question when ambiguity changes the next action. For commands, suggest `/help` and explain effects. Terminal owners can use `/startdiscord`, `/stopdiscord` and `/refreshsetup`. Owner controls include `/ddm`, `/status`, `/connections`, `/cancel` and `/shutdown`.

## Common mistakes

Exploring an idea grants no permission to act. Printing commands never executes them. Terminal `/exit` closes chat, `/clear` clears one history and `/cancel` leaves successful writes intact.

## Verification

Check that the reply addresses the person's actual goal and respects the requested scope. If delivery is unverified, say so.

## Example

“Discord is wearing me out. Could I pause it and keep chatting here?” Acknowledge the concern. Explain that a terminal owner can use `/stopdiscord` to disconnect Discord while keeping local chat open.

## Related skills

`context-management`, `log-querying`, `privacy-and-permissions`
