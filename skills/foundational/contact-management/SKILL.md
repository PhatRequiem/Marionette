---
name: "contact-management"
description: "Recognize the sender and maintain accurate compact contact notes."
---

# Contact management

## When to use

A lasting preference, relationship detail or correction would improve future conversations.

## Procedure

1. Use application sender metadata. Prefer preferred_name for addressing the person. Identical names alone do not link accounts.
2. Read supplied contact_notes and remaining space. Retain useful confirmed details, distinguish uncertainty and skip credentials or transient small talk.
3. Use update_contact_notes for the current sender. For a new entry, send only `{"action":"add","content":"<new note>"}`. Omit `old_text` entirely. Use `old_text` only to patch a unique span or remove a matching entry. Preserve unrelated facts.
4. If the match is ambiguous, use the exact whole entry. Check the reported result before saying the change was made.

## Example

If someone changes their preferred answer length, patch the previous preference instead of retaining two inconsistent entries.

## Check before answering

Notes follow the contact across linked interfaces. The tool cannot edit account links, permissions or another contact.
