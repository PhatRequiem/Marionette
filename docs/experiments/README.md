# Experiment reports

Use [setup](../setup.md) for the active runtime and [offline verification](../setup.md#verification) for current checks. The reports below describe the checkout, data and settings used at the time. Older paths, commands, access rules and model choices may have changed.

| Recorded in 2027 | Report | What was checked |
|---|---|---|
| Jan 1 | [Diagnostic recovery](log-recovery-2027-01-01.md) | Long tool sequences, verified changes, live 9B failure diagnosis and fresh-session retries |

| Recorded in 2026 | Report | What was checked |
|---|---|---|
| Dec 31 | [Phase 8 integration](phase-8-integration-2026-12-31.md) | Post-cleanup 9B session, contact isolation, tools, browsing, rollover, cancellation, RAM diagnostics and SQLite recovery |
| Dec 28–31 | [Skills V1 through V1.5](skills-2026-12.md) | Discovery, upgrades, model behavior, scratchpads, unintended writes and controlled browsing |
| Dec 28–31 | [Setup verification](setup-verification.md) | 9B loading, generation and offline regression checks |
| Nov–Dec | [Log queries](log-queries-2026.md) | Archive and synthetic queries, live Discord answers, timing units and unsupported claims |
| Nov 10–11 | [Diagnostic storage and resets](diagnostics-2026-11.md) | Text snapshots, SQLite recording, the 500 MB RAM buffer and live memory reset |
| Nov 10–11 | [Tool coordination and personal memory](tool-coordination-2026-11.md) | Qwen-Agent, contact note operations, early Discord access, soul edits and migration |
| Nov 10 | [Separate conversations and RAM cache](conversation-cache-2026-11-10.md) | Linked accounts and synthetic switching with a 9 GiB cache |
| Nov 10 | [Shared infrastructure relocation](shared-infrastructure-relocation-2026-11-10.md) | Runtime and model moves, checksum verification and launcher checks |
| Nov 9 | [Return to Q4](q4-return.md) | 4B Q4_K_M verification for infrastructure testing |
| Nov 9 | [BF16 switch](bf16-switch.md) | 4B BF16 weights and GPU behavior |
| Nov 8 onward | [Between-turn rollover](idle-rollover.md) | Token budgets, trimming and cache reuse through 65,536 tokens |
| Nov 8 | [Baseline V1](baseline-v1.md) | Original direct-inference terminal checkpoint |

For the saved recovery tag and its verification, see [baseline V4](../baseline.md). For new evaluations, record the exact configuration, test method, observed outcome and remaining uncertainty. Keep personal profiles, transcripts, logs and raw run output out of Git.
