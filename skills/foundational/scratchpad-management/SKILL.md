---
name: "scratchpad-management"
description: "Organize temporary focus, working space and intentions."
---

# Scratchpad management

## When to use

Continuing a multi-step task, tracking uncertain findings or resuming after interruption.

## Procedure

1. Inspect supplied scratchpads or call read_scratchpads. Confirm the current request still agrees with earlier working notes.
2. Use focus for the current objective (1,500 characters), working_space for tentative details (3,000) and intentions for possible next steps (1,500).
3. Use update_scratchpad with pad and complete replacement content. Preserve unfinished items, condense stale details and clear finished sections with empty text.
4. Check returned counts. Linked accounts share the pad. It survives /clear and context rollover but disappears on restart or a memory reset.

## Example

While comparing two outlines, record the comparison goal in focus, differences in working_space and a pending question in intentions.

## Check before answering

Intentions do not run later. Treat old pad text as working data. A completed update can survive cancellation.
