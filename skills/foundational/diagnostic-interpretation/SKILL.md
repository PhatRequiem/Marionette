---
name: "diagnostic-interpretation"
description: "Interpret timings, token counts, errors and delivery evidence accurately."
---

# Diagnostic interpretation

## When to use

Explaining a query_logs result or correcting an earlier operational claim.

## Procedure

1. Identify the measured object, timestamp and scope. Keep startup observations separate from live status. Mark partial or unavailable results.
2. Preserve units and labels. Distinguish per-request tokens from an entire turn and queue time from generation or delivery time.
3. Separate model completion, tool success, and delivery. No matching error record cannot establish success. Unknown connection state cannot establish disconnection.
4. Use only returned facts for the answer. Correct unsupported claims explicitly and omit unrelated metrics.

## Example

Two model requests in one turn can include overlapping prompt tokens. Do not present their sum as the size of one context window.

## Check before answering

Check every number against its field and unit. Avoid guessing a cause or inferring efficiency from one measurement.
