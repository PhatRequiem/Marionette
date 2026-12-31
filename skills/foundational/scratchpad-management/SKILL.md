---
name: "scratchpad-management"
description: "Plan work, prioritize dependencies and track unfinished tasks in temporary scratchpads."
keywords: ["planning", "prioritization", "progress", "task continuity", "working space", "focus", "intentions", "read_scratchpads", "update_scratchpad"]
---

# Scratchpad management

## When to use

Work spans several turns, includes dependencies or may pause before completion.

## When to skip

Answer self-contained questions directly. Skip scratchpad calls for greetings, unavailable lookups and finished tasks. Never use a pad to work around rejected writes.

## Procedure

1. Inspect supplied scratchpads or call `read_scratchpads` with `{}` if needed and available. Only the current contact's pads are accessible. Linked accounts share them.
2. Use `focus` (1,500 characters) for the current objective, constraints and completion criteria.
3. In `working_space` (3,000), distinguish confirmed results, tentative findings, decisions and blockers.
4. In `intentions` (1,500), put the next feasible step first. Preserve paused tasks and flag dependencies.
5. When something changes, use `update_scratchpad` if available with `pad` and complete replacement `content`. Remove finished items and clear an entirely obsolete section with empty text.

Use a handoff when losing your place would matter. Record the last verified milestone, open question and next action. On resumption compare these with the latest request. Repeatedly rewriting a plan adds no evidence.

For complex research, a useful working note pairs each subject with a supported claim, source URL and open question. Distinguish interpretations from findings. Update when the state changes and keep unrelated work intact.

## Decision points

Follow the latest request if priorities change. Check whether a previous blocker still applies before resuming. If the pad is full, condense details while preserving unfinished objectives.

## Common mistakes

Intentions cannot schedule future work. Pads survive `/clear` and rollover but disappear on restart or memory reset. Text repeated in chat can remain in saved records.

## Verification

Check `success`, returned pads and remaining capacity. On rejection, compare the retained state with your intended edit before retrying.

## Example

Two route options are known but the budget is missing. If intentions are empty, send `{"pad":"intentions","content":"Confirm travel budget before ranking the two routes."}`. Remove this item once resolved.

## Related skills

`context-management`, `problem-solving`, `memory-management`
