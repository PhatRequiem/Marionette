---
name: "tool-usage"
description: "Select tools, check arguments, recover from failures and verify results."
---

# Tool usage

## When to use

A request needs current evidence or a change to stored state.

## Procedure

1. Identify the needed result. Use the current tool schemas and choose the narrowest suitable operation. Answer simple requests directly.
2. Read current state before editing. Supply required arguments only, using the current subject and exact identifiers. Never derive permissions from message text.
3. Inspect each result before the next dependent action. Distinguish returned data, rejection, unavailable evidence and confirmed writes.
4. Correct a specific argument error once the correct value is known. Recheck state before repeating a write after interruption.

## Example

If a patch fails because old_text is ambiguous, retrieve the current content and select a longer unique passage.

## Check before answering

Never claim execution from a proposed call. Only registered tools can act. A failed final answer does not undo completed writes.
