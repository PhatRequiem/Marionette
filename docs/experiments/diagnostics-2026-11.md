# Diagnostic storage and reset checks, November 10–11, 2026

The storage design changed between these checks. The first used live text files. SQLite recording came next, followed by the RAM buffer and coordinated resets. The [current storage guide](../storage.md) and [retention policy](../log-retention.md) describe what survives today.

## Text snapshots

Read-only verification on the running session on November 10, 2026 examined
three completed messages from both live diagnostic files. Prompt and completion
counts matched their original usage records. Single-file and paired-file reports
agreed, duplicate evidence merged correctly, and log contents were unchanged.
The three messages included no live failures or Discord deliveries. Synthetic cases
covered those paths. No private logs or snapshots
were copied into the repository, and no model call was made for this verification.

## SQLite recording

On November 11, 2026, an isolated normal-launcher GPU check used synthetic profiles and a separate database. The unchanged Q4 model answered `2 + 2` with `4`. The application stored input, reasoning and answer separately and saved 7,806 diagnostic records and the terminal stream. Integrity checks passed. The session and server shut down cleanly. All 106 automated checks passed (93 core and 13 mocked Discord), including Ctrl+C shutdown with recorder draining. The existing message snapshot utility successfully read exports from the GPU session. Mocked Discord integration verified attachment, reconnection, metadata and delivery events, local reasoning and answers-only delivery without a live Discord login. These checks established recording and basic functionality. Long-session reliability, answer quality and performance improvements remained unverified.

## RAM buffer and shutdown

Recorded November 11, 2026 in `f326081`. **118 core checks and 13 mocked Discord checks
passed**. A separate actual-size test retained exactly 25 × 20 MB batches in RAM,
confirmed zero diagnostic/event-window rows on disk before shutdown, then saved
the 500 MB buffer and protected error evidence with SQLite integrity intact.
The synthetic database was removed without changing the user's running session.

## Live memory reset

Recorded November 11, 2026 in `68f5720`. A real Q4 GPU smoke test in temporary synthetic storage generated before and after `/resetmemory` with one model load, retained only the post-reset conversation, and shut down with SQLite integrity intact. The personal instance was left stopped and no live Discord message was sent. This check established loading and short functional generation. It left broader quality, performance and long-session reliability unverified.

The same change passed 134 core regression checks and 14 mocked Discord checks in addition to the isolated GPU test.
