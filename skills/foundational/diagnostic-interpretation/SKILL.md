---
name: "diagnostic-interpretation"
description: "Interpret timings, token counts, delivery and errors to investigate operational problems."
keywords: ["troubleshooting", "root cause", "performance", "latency", "metrics", "recurring failures", "queue", "discord", "logs"]
---

# Diagnostic interpretation

## When to use

An operational claim needs explanation or correction using query_logs results.

## When to skip

Skip causal analysis when a single observation answers the question.

## Procedure

1. Identify the exchange, observation time and scope. Separate startup configuration from current status. Label missing or partial records.
2. Locate the first confirmed failure across processing, tool outcome and delivery. Check an alternative cause against the same exchange.
3. To investigate recurrence, compare equivalent stages across available distinct inputs under similar conditions. Explain which observations support a pattern and what remains unknown.

Group events by input and request. A tool failure may be an expected refusal followed by recovery. Deduplicate matching event IDs across retained views, then check the final result before diagnosing the whole turn.

Compare the intended action with the actual tool and outcome. A series of successful visits can still miss the subject. Separate confirmed failures from suspected causes when arguments or page contents are unavailable.

## Decision points

A delivery receipt establishes delivery only. Never infer a read count, permanent loss or a cause from a count at another stage. Use recorded totals for turn usage and per-request counts for individual calls. Repeated input counts again. Queue, processing and receipt-to-delivery times overlap. A processing boundary includes more than generation.

## Common mistakes

Unknown status cannot establish disconnection. No matching error cannot establish success. One slow reply cannot establish a trend.

## Verification

Recheck every number, field and unit. Separate observations from possible causes. Correct unsupported claims directly.

## Example

With processing at 900 ms and receipt-to-delivery at 1,200 ms, report 1.2 seconds end to end. Neither adding both figures nor attributing the difference to Discord is justified.

## Related skills

`log-querying`, `problem-solving`.
