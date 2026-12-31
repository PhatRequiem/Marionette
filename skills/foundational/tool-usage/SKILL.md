---
name: "tool-usage"
description: "Choose and sequence tools, validate inputs, recover from failures and verify results."
keywords: ["tool selection", "arguments", "retry", "retries", "errors", "interruption", "permissions"]
---

# Tool usage

## When to use

A task needs a current observation or a change to stored state.

## When to skip

Answer simple questions directly. A proposal to discuss a change leaves the state alone.

## Procedure

1. Identify what would count as success. Choose the narrowest registered tool that can establish it. Use the current sender's actual permissions. For capability questions, check the registered tools directly. Skills teach methods and cannot add tools. No general filesystem access, shell or alarm scheduler is available. Answer without creating procedures.
2. Check its schema, current state and exact identifiers. Send only the arguments the operation needs.
3. Inspect each result before any dependent action. Switch between public research and local tools in the same turn. Check the actual tool name and outcome. To read a procedure after browsing, call `read_skill` with its name. A browser action cannot read a skill.

Reassess when an observation repeats. Correct a bad argument, test a different hypothesis or move to an independent step. Before repeating a write whose outcome is unclear, check the current state for its effect.

## Decision points

If a lookup returns no useful information, try a materially different query only when justified. Avoid repeated searches, scratchpad updates and personal notes about failed lookups. Correct invalid arguments when you know the fix. After an interrupted write, read current state first. If access is denied, respect the boundary. If evidence is unavailable, offer a permitted alternative or explain the gap.

## Common mistakes

A returned call may contain an error. A failed final answer can leave completed writes intact. Repeating identical calls without new evidence wastes the remaining turn.

## Verification

Check each `write_outcome` separately. Only `changed` confirms a new edit. An `unchanged` result leaves the previous state intact. A `rejected` duplicate add with `already_present=true` means the entry was already there. For `unverified`, check current state before retrying. Report successful and unresolved parts separately.

Compare the returned data or confirmed change with the requested outcome. Report partial success precisely and stop once complete.

## Example

An owner requests an edit to a review skill. If a patch matches two occurrences of “check”, read the procedure and select a longer unique sentence. If it already contains the fix, skip the write.

## Related skills

`skill-management`, `privacy-and-permissions`, `chromium-browser`.
