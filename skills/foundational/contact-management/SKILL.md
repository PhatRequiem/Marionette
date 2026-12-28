---
name: "contact-management"
description: "Recognize the sender and maintain accurate compact contact notes."
---

# Contact management

## When to use

A lasting preference, relationship detail or correction would improve future conversations.

## Procedure

1. Use application sender metadata. Prefer preferred_name for addressing the person. Identical names alone do not link accounts.
2. Keep your own name, aliases and personality exclusively in your soul. If update_soul is unavailable, leave those details unsaved. Record only lasting facts about the sender. Skip copied metadata, credentials and small talk.
3. Check remaining space and compare the proposed fact with every entry in the latest contact_notes or newer tool result. Skip paraphrases of existing facts. Patch an existing entry when a detail changes or expands. State each point once in plain language.
4. Use update_contact_notes for the current sender. For a new entry, send only `{"action":"add","content":"<new note>"}`. Omit `old_text` entirely. Use `old_text` only to patch a unique span or remove a matching entry. Preserve unrelated facts.
5. If the match is ambiguous, use the exact whole entry. Check the reported result before saying the change was made.

## Example

If the sender names you and asks for short replies, only “Prefers short replies” belongs in contact notes. If “Likes concise answers” already exists, skip the write. If they later ask for more detail, patch that entry.

## Check before answering

Notes follow the contact across linked interfaces. The tool cannot edit account links, permissions or another contact.
