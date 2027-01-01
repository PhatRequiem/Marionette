# Log query evaluations, November and December 2026

These observations cover different model versions and request formats. For the active fields, scope and limits, see [log queries](../log-queries.md). Successful retrieval and delivery alone cannot establish whether the model explained the result correctly.

## Archive and synthetic checks

Recorded November 11, 2026 in `d08219b`. The handler was exercised through forms against the saved multi-user archive
for processing, delivery, errors and previous-message retrieval, and against the
local startup sheet. A fresh synthetic main-chat instance returned current health,
registered tools and idle state.

The 4B Q4 trial used isolated synthetic records, the usual sampling settings and a
65,536-token context. For five natural-language questions, the model selected the correct
setup, status, processing, delivery and errors forms. The model used the returned
startup fact, preserved unknown Discord status, reported the fixture’s 120 tokens,
reported recorded delivery and recognized no matching failures. All five finished
with `stop`. These examples left general answer quality and long-session reliability
unverified. The test sent no Discord messages and wrote nothing to personal profiles.

## Live Discord check

A small live Discord check on 2026-11-12 with the 4B Q4 model exercised explicit
argument examples and the follow-up instruction in `prompts/log-results.md`.
All four exchanges completed and were delivered. The model queried setup for
model identification and used two log calls for a previous-message report.
It also answered an implementation question from retained context without a new lookup.

Retrieval and delivery worked. Manual review found several issues.

- A delivery duration was reported correctly in seconds, then mislabeled as milliseconds elsewhere in the same answer.
- The model added unsupported efficiency judgments and a model-size claim.
- Responses remained longer than the brief-answer instruction requested.
- The follow-up reminder applied only after a fresh log result in the current turn. Answers drawn solely from retained context lacked that reminder.

The check had no control group or accuracy benchmark. The informal percentage discussed during review is not an evaluation
score. No transcripts, personal identifiers or raw logs are included here. Private
runtime evidence follows the normal retention and memory-reset policy.

## Isolated 9B check

Recorded December 28, 2026 in `e021bf1`. An isolated 9B Q4_K_M run exercised GPU, model file, registered tools and previous-turn request count queries. The report did not include a score or a comparison against the earlier model.
