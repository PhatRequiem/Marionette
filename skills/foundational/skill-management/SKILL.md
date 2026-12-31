---
name: "skill-management"
description: "Discover, apply, create and revise reusable text procedures."
keywords: ["list_skills", "read_skill", "manage_skill", "skills", "patch", "edit", "revision", "duplicates", "keywords", "learn"]
---

# Skill management

## When to use

You need a method or have a verified lesson or explicit teaching worth retaining.

## When to skip

Skip simple chat. If the existing method already works, apply it without rewriting.

## Procedure

1. Use list_skills with a short query. Try synonyms or omit query if needed. Follow next_page as page. Use read_skill with the exact name. Guests see originals. Owner reads may include private procedures.
2. Compare triggers and outcomes to avoid duplicates. For a proposed procedure use list_skills with compare_content to check possible_overlaps. Read close matches before deciding. A partial_match indicates weaker search results. If a warning reports damaged files, leave them untouched and tell the owner. Only the owner has manage_skill. For changes, read the latest revision first. Stop for operator review on base_changed or name_conflict.
3. Send action and name. For patch include revision, unique literal old_text and new_text. For edit include revision and complete replacement content. Preserve unrelated guidance. Originals stay intact.
4. For create use a unique name up to 64 lowercase ASCII letters or digits with single internal hyphens, a one-line description up to 200 characters and content up to 6,000. Optional keywords are up to 10 distinct search phrases of 40 characters each. Copy an exact supplied body verbatim, without headings or additions. Only when drafting your own procedure, include triggers, steps, pitfalls, an example and a check. Omit file headers.

## Decision points

Prefer a patch for one change. On stale or ambiguous edits read again and adjust the revision or selected passage only if the change is still needed. After interruption check saved state before retrying. Whitespace changes alone do not make a distinct method. If creation reports an identical procedure, stop and report its existing name. Omit keywords on edit or patch to preserve them. An empty list clears them.

## Common mistakes

Exclude personal facts, credentials, transcripts and executable instructions. Skills survive /resetmemory. Procedures cannot grant access, delete skills or install tools.

## Verification

Report keyword phrases directly from the returned keywords list. Keep them separate from procedure content. Check success and revision. Read back the saved change, verify the intended result and stop. Treat changed=false as no new revision. Report failure honestly.

## Example

After reading outline-review at revision 2, if “Check goals.” occurs once and a consequence check is missing, use `{"action":"patch","name":"outline-review","revision":2,"old_text":"Check goals.","new_text":"Check goals and consequences."}`. Confirm both checks are present.

## Related skills

`self-reflection-and-learning`, `privacy-and-permissions`.
