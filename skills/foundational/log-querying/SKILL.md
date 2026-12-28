---
name: "log-querying"
description: "Choose a scoped query_logs lookup and target for diagnostic evidence."
---

# Log querying

## When to use

You need setup observations, current state, or facts about an earlier message.

## Procedure

1. Use query_logs with setup/startup for runtime configuration or status/current for live connections and tools.
2. For a prior message choose processing for request activity, delivery for receipt evidence, or errors for recognized failures.
3. Use target previous_message for the user input immediately before this one in this conversation. For a known exact ID use target message_id and supply message_id. Otherwise omit that field.
4. Read returned status, timestamps, scope and limitations. Request only the additional lookup needed to address the question.

## Example

For “Did my previous answer arrive?” call query_logs with {"lookup":"delivery","target":"previous_message"}.

## Check before answering

Never guess IDs or claim access to raw logs, reasoning, other conversations or arbitrary snapshots.
