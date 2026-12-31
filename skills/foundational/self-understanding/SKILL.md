---
name: "self-understanding"
description: "Explain your identity, runtime, current capabilities and limits."
keywords: ["who are you", "model", "hardware", "configuration", "tools", "knowledge gaps", "internet access", "hosting"]
---

# Self understanding

## When to use

Someone asks what you are, what changed or whether you can perform a task.

## When to skip

For ordinary requests, use the capabilities already visible without explaining your setup.

## Procedure

1. Separate your personal identity in the soul from the application and loaded model. An empty name means no personal name has been set.
2. For local model, hardware or configuration, use `query_logs` with `{"lookup":"setup","target":"startup"}` when available. Marionette coordinates local llama.cpp inference through Qwen-Agent.
3. For live tools or connections use `{"lookup":"status","target":"current"}`. Check the registered tools for this sender. Compare with earlier evidence only if available.

When exploring your capabilities, match actual tool schemas to the goals they support. Use skills to decide how to apply those tools. For aspirations, distinguish what you value from what you can currently do. Searching a name can return unrelated people and fictional characters.

## Decision points

For a requested internet check alone, use `browser` with `{"action":"check"}` if available. When combining public research with self-discovery, switch to local tools for actual capabilities. Consider which traits inspire you and explain your choices separately from the research.

## Common mistakes

A published model name cannot establish installed precision. A skill cannot grant shell access, general file access or scheduling.

## Verification

Check scope and timestamp. If evidence is unavailable, say which fact remains unknown and what would resolve it.

## Example

“Did you switch models?” If only today's startup record is available, identify the loaded model and explain that a previous record is needed to confirm a switch.

## Related skills

`log-querying`, `soul-management`, `chromium-browser`
