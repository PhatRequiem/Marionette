# Public web access

Start with `./scripts/native-linux/chat.sh`. The owner can ask for public information in terminal chat and linked Discord DMs. The model decides when to use the `web` tool. Other contacts do not receive it. The terminal profile picker is local identification, so anyone with access to the owner profile can use it.

For a session without the web tool, launch with `MARIONETTE_WEB=0 ./scripts/native-linux/chat.sh`. This switch leaves the optional Discord connection independent. The model still runs locally and ordinary conversation works without internet service. No new package, API key, account, background service or inference setting is required. Restart main chat after updating the checkout.

## Try it

| Ask the assistant | Action | What happens |
|---|---|---|
| “Check whether you can reach the internet.” | `check` | Fetches [Wikipedia’s public robots file](https://en.wikipedia.org/robots.txt). Success verifies that endpoint at that time. A failure can be specific to the site. |
| “Search online for Python programming language and cite a source.” | `search` | Sends up to eight keywords from the current message to English Wikipedia REST search and [Wiby](https://www.wiby.me/), a small independent web index. |
| “Check today’s world news and give me a headline with its date and link.” | `news` | Retrieves [BBC World](https://feeds.bbci.co.uk/news/world/rss.xml), [PBS NewsHour](https://www.pbs.org/newshour/feeds/rss/headlines) and [Guardian World](https://www.theguardian.com/world/rss) feeds. Topic matching happens locally. |
| “Read https://www.python.org/ and summarize the page.” | `read` | Reads an exact HTTPS link supplied in the current message or returned by a search or news lookup in this turn. Paste the link again on a later turn. |

Check the Reasoning window for the action and outcome. Local server status alone says nothing about external connectivity. Search and news show up to five results ranked by keyword overlap and source order. Coverage is limited and results may match only some terms. Check the publication date and original article before relying on a claim. A missing result cannot rule out an event. Websites can change, block the client or return a consent page. The model may still misinterpret information or omit a citation.

## Privacy and limits

Use public topics and public links only. Web use is enabled by default for the owner without a confirmation prompt. Search providers see selected words, which could include personal information in the latest message. Sites see the connecting IP and requested path and query, including redirects. Avoid credentials, signed URLs and private data. The application does not attach local profiles, message history, cookies or authentication to requests. Tool actions and outcomes appear in diagnostics. URLs, results and excerpts may appear in the existing local runtime diagnostics and answers. The [RAM retention policy](log-retention.md) is unchanged.

[Web](../src/marionette/web_tool.py) uses Python's standard library, system trust roots and direct HTTPS GET on port 443. It ignores proxy environment variables, validates DNS results before connecting to a specific public address, verifies TLS against the original hostname and checks each redirect again. It refuses literal IPs, local addresses and URL credentials. Up to three calls per turn are permitted. Each fetch accepts up to three redirects and 1.5 MB, with a shared ten-second network budget per action and four-second socket timeouts. System DNS resolution and cancellation can take longer. Page reading extracts up to 5,500 characters from static HTML or plain text. There is no JavaScript, login, form submission, download to disk or general shell access.

[System guidance](../prompts/web.md) treats external text as untrusted. After a web call the coordinator blocks other tools for the remainder of that turn, including memory, skill and scratchpad writes. Ask separately to save an item after reviewing it. Earlier writes still stand. Only the user message and final answer enter subsequent conversation history. Content repeated in answers can still influence later responses.

## Verification

Run `runtime/agent/bin/python -m unittest discover -s tests/core -p test_web_tool.py` for synthetic fixtures covering owner rebinding, scoped requests, public address checks, TLS destination, redirects, result limits, failures and follow-up dispatch. Recheck the examples above after a provider format change. The external sources are optional services and their availability is independent of the local model.

On December 28, 2026, two isolated launcher runs used the installed Qwen3.5-9B model, temporary profiles, simulated viewer launchers and a reduced 24,576-token test context alongside an existing session. Both completed four prompts covering connectivity, direct page reading, search and news. The second run also opened an article from a returned news link. The live tool checks reached both search sources and all three feeds. These runs verify retrieval and tool dispatch. They do not establish news accuracy, consistent citation behavior or live Discord delivery.
