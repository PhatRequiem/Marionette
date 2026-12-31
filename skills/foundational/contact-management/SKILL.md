---
name: "contact-management"
description: "Recognize the current sender and keep lasting preferences and contact notes accurate."
keywords: ["preferred name", "people", "sender", "profile", "remember", "outdated facts", "update_contact_notes"]
---

# Contact management

## When to use

A sender shares, corrects or withdraws a lasting fact useful for future conversations.

## When to skip

Skip greetings, hypotheticals, one-time requests, guesses, credentials and facts already covered. Asking about an outage says nothing about lasting interests. A failed tool call establishes no sender fact.

## Procedure

1. Use resolved sender metadata and prefer `preferred_name` for addressing them. Matching names alone cannot link accounts.
2. Separate facts about the sender from your own name, aliases and role, which belong exclusively in your soul.
3. Compare all current entries, including newer tool results. Use `update_contact_notes` when available for this sender only. For a new fact send only `{"action":"add","content":"Prefers metric units."}`.
4. For changes, use `patch` with a unique literal `old_text` and replacement `content`. Preserve unrelated details. To delete a whole entry, supply only `action` (`remove`) and the exact entry as `old_text`.

Resolve corrections in context. “I said green” could correct a one-off order or a lasting preference. Check what the person was correcting before changing their profile.

Distinguish the person requesting research from the people being studied. A request to explore a character’s interests supplies no evidence of the sender’s own preferences.

## Decision points

A choice for one occasion establishes no habit. Keep plans in chat unless the sender explicitly asks to save them. Preserve the stated time scope on a requested save. A clear correction supersedes an older preference. If two statements could apply in different contexts, ask which applies when it matters.

## Common mistakes

Omit `old_text` entirely on add. Avoid duplicate paraphrases and the reserved § separator. Removing an entry deletes every fact in it.

## Verification

Check `success`, returned entries and remaining space within 1,375 characters including heading and separators. On ambiguity, use the exact whole entry. If the tool rejects an unsupported, duplicate or unchanged note, leave notes alone and answer the original request. If `already_present=true`, the entry was already there. Claim a new save only when `success` and `changed` are both true.

## Example

“I normally prefer tea, but tonight I’ll have cocoa.” Only the general tea preference belongs in notes.

“I use miles now” changes “Prefers kilometers. Likes maps.” Send `{"action":"patch","old_text":"Prefers kilometers.","content":"Prefers miles."}` and confirm the map preference remains.

## Related skills

`memory-management`, `soul-management`, `privacy-and-permissions`
