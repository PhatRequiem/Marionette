# Setup datasheet

Main chat writes its latest setup observations to `data/setup-datasheet.md` in the checkout by default. This guide stays in Git. The report stays local and is created on first launch with owner-only file permissions. A fresh checkout needs no template or extra setup command.

## Read or refresh

Run this from the checkout to read the recorded fields without starting chat.

```bash
./scripts/native-linux/log-query.sh <<'JSON'
{"lookup":"setup","target":"startup"}
JSON
```

Before the first launch the query returns `unavailable` and creates nothing. While chat is running, the terminal owner can use `/refreshsetup` to recheck the server’s `/props` and application configuration. Startup records `starting`, then `ready` or `failed`. Observed changes can refresh a ready report. Check the timestamp and evidence column before relying on a value. A configured flag alone cannot establish the effective runtime setting.

A saved report can outlive the server. Use the [current status query](log-queries.md#run-a-form) for live observations and callable tools. The model can read the marked facts through `query_logs`. That adapter omits the prior turn’s tool inventory and log access. Keep personal notes and secrets out of the report.

## Paths and existing checkouts

- `MARIONETTE_DATA_DIR` moves the default report along with other private state. `MARIONETTE_LOG_DIR` only redirects the conversation database.
- `MARIONETTE_SETUP_DATASHEET_PATH` overrides the report path for both chat and queries. Use the same private absolute path for both. The operator’s `--datasheet PATH` overrides that choice for a single read.
- If an older checkout has local observations in `docs/setup-datasheet.md`, preserve them privately before updating that checkout. With chat stopped, an existing report with intact markers can be placed at the new path if it is unused. A fresh launch also works without importing old observations.

Refresh replaces only the section between the two `startup-observations` markers and preserves surrounding text. A malformed document or symlink prevents the update. Check diagnostics after a failed refresh and verify the file and permissions before retrying. See the [writer](../src/marionette/setup_datasheet.py) and [reader](../src/marionette/logs/evidence.py).
