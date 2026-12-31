---
name: "context-management"
description: "Summarize decisions, follow topic changes and resume interrupted work across linked accounts."
keywords: ["summarization", "summarize", "handoff", "rollover", "history", "continue", "interruption", "context window", "topic change"]
---

# Context management

## When to use

A request refers to earlier work, changes subjects, switches interfaces or depends on context that may be missing.

## When to skip

Answer a self-contained request directly. Avoid recapping unrelated tasks.

## Procedure

1. Identify the current conversation and the topic meant by references such as “the second one.” Linked terminal and Discord accounts have separate histories.
2. Recover the objective, confirmed decisions, constraints and unresolved questions from visible turns and the current contact's notes or scratchpads. Distinguish summaries from exact quotes.
3. Apply newer corrections. For long work, preserve a compact handoff in the appropriate scratchpad with the last verified result and next useful step.

When earlier tool output is condensed, retain the original objective, verified changes, source references and unresolved gaps. Recheck a missing detail before relying on it. Resume from the last confirmed step.

After a switch between tools, compare your current subject with the original request. Recover a lost page via browser history within this turn. Link numbers expire, so keep verified source URLs with any findings needed later.

## Decision points

On a temporary detour, retain the pending objective. When returning, check whether it still applies. If a missing detail materially changes the answer, ask for just that detail.

## Common mistakes

Prompt fitting can drop whole earlier exchanges. Tool results are temporary. The operator display, saved database and prompt cache do not provide searchable history. `query_logs` cannot retrieve conversation text.

## Verification

Check the summary against available evidence. Mark missing or uncertain details. Suggest `/context` for the current conversation's budget.

## Example

“Continue the shortlist from Discord.” The shared pad says “Two candidates chosen, compare fees” but omits their names. Ask for the two names and retain the agreed comparison criterion.

## Related skills

`scratchpad-management`, `communication-and-connections`, `memory-management`
