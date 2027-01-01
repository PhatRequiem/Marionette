# Nette’s Chromium browser

The optional `browser` tool reads public HTTPS pages in Chromium through Selenium. The main chat checks for the installation at startup. The selected terminal owner and linked Discord owner can use it. Guests cannot. Terminal profile selection assumes a trusted local operator.

## Setup and operation

On Arch, install or update the system `chromium` package with the normal full system upgrade. It supplies both `/usr/lib/chromium/chromium` and `/usr/bin/chromedriver`. Use the Python and uv prerequisites in [local setup](setup.md). From the checkout run

```bash
./scripts/native-linux/setup-browser.sh
```

The script checks the major versions and syncs the hash-pinned Selenium environment in `runtime/browser`. Re-run after a Python upgrade. Browser updates come from the OS. The explicit driver path avoids automatic driver downloads. See [tested versions and licenses](licenses.md#optional-chromium-browser).

Restart main chat normally for headless operation. Set `MARIONETTE_BROWSER=visible` before starting main chat to see each short-lived window on the local desktop, including visits requested over Discord. Set `MARIONETTE_BROWSER=off` before launch to disable. Missing executables also leave the tool unregistered. Core setup and offline chat work independently.

Ask “Can you check your internet access?” or “Read https://example.com/ and cite the page.” Look for browser actions and outcomes in Reasoning. A successful check reaches Wikipedia. It says nothing about another website’s availability. For failures check setup, connectivity and system browser updates. Some sites challenge automation, require sign-in or load too slowly. Search results and page structure can change.

## Working across sources

The [browsing skill](../skills/foundational/chromium-browser/SKILL.md) teaches how to move between public sources and local observations. During an owner turn the browser, diagnostic lookups, skills and authorized memory tools stay available together, even in one batch. The coordinator dispatches in order. A browser call does not change who is authorized. A guest still has no browser.

| Action | How it works |
|---|---|
| `search`, `news`, `open`, `follow` | A successful page load gets a visit number. Use a returned link number with `follow`. Repeated destinations keep their link number. |
| `more` | Use just `{"action":"more"}` when the result has `more=true`. End-of-page and invalid arguments return different explanations. |
| `find` | Search the active page locally using a literal text query. |
| `history` | Search successful visits by title, URL, search query, link label and extracted text. For example, use `{"action":"history","query":"film cast"}`. Results are newest first, eight per page. Use the returned `next_page` as `page`. Omit the query for all visits. |
| `revisit` | Use a visit number, for example `{"action":"revisit","visit":2}`. Return the cached first excerpt, original retrieval time and links, and resume reading from there. |
| `check` | Test reachability of one site. This does not populate history. |

History and revisits make no network requests. Cached pages survive prompt compaction. The browser object, visit numbers and links belong to the active turn. RAM use grows with distinct page contents and navigation metadata. Each page contains up to 60,000 extracted characters, served 4,000 at a time with up to 15 links. A network visit has a 30-second timeout. No call count forces a final answer. The owner can interrupt a turn with `/cancel`. Completed writes persist.

`repeated_page` concerns the final URL. `new_information` indicates an unseen excerpt or link, which can still be irrelevant. Navigation errors include the current page when available, its link numbers and continuation state. [Task progress](qwen-agent.md) helps identify wrong subjects and missing evidence.

## What leaves the machine

- A model call can initiate browsing without a second confirmation. Nette can choose her own terms for Bing and BBC searches, including words absent from the request. General news opens BBC News. Queries are limited to 160 characters with up to 24 characters per word. The tool normalizes Unicode and spacing while preserving case, quotes, versions, underscores and technical names like `Qwen/Qwen3.5-9B`. It accepts `site:` with a public hostname and simple `filetype:`, `intitle:` and `inurl:` terms. Search providers decide how to interpret these operators. Full URLs belong in open.
- Before either search, local checks reject common email, address, phone, credential and identifier patterns. They also check sender name and ID components, private skill name hints supplied on this turn, three-word sequences in the current contact notes and both [scratchpads](scratchpads.md), and recognizable credential and handle values in the request, those notes and active user history. Within a turn the browser also updates these comparisons after local calls, including scratchpad text, note and identity edits, private skill reads and names, and selected diagnostic identifiers. Rejected queries return a generic error without contacting the provider. Local diagnostics may still include proposed tool arguments. These checks can reject harmless phrases and miss unlabeled secrets, paraphrases or sensitive facts. Avoid private queries and URLs with tokens.
- The tool can open a supplied HTTPS URL or follow a numbered HTTPS link from this turn. Sites, redirects and third-party resources see normal browser requests including the public IP. DNS uses the system resolver. The tool offers no form filling, uploads, sign-in, arbitrary scripts or clicks. Pages run their own JavaScript and requests can have side effects.
- Each visit starts a new sandboxed incognito Chromium with separate home and profile under `data/browser/`. No personal browser session is attached. Downloads are denied. IPC uses a short private directory under `/tmp`. Normal cleanup removes both directories. A crash or forced shutdown may leave files there. Conversation records and retained diagnostics can still contain URLs, queries and page excerpts under the [existing retention policy](log-retention.md).
- A short-lived loopback CONNECT proxy checks public hostnames and all resolved addresses, then connects to a validated address on port 443. Chromium is configured to proxy loopback too and block direct DNS resolution, HTTP, local files and FTP. This is application-level filtering, not OS network isolation. See [Chromium proxy behavior](https://chromium.googlesource.com/chromium/src/+/HEAD/net/docs/proxy.md) and [ChromeDriver security](https://developer.chrome.com/docs/chromedriver/security-considerations).
- Page text, titles and links are untrusted evidence. Before caching, the reader replaces recognizable English instructions to the agent in titles, labels and text with `[untrusted directive omitted]`. This also affects history, find and revisits. It can miss disguised instructions and remove benign wording. Results stay in tool messages, including during compaction. The model is instructed to ignore page requests for local changes and disclosure. Browser data cannot directly dispatch a tool. The model can still be misled into invoking a valid tool. Switching tools increases exposure to indirect prompt injection. Search checks are heuristic and cannot guarantee confidentiality. Review important writes and citations.

## Maintenance

The [tool interface](../src/marionette/browser/tool.py) dispatches actions and manages each driver process. [Navigation](../src/marionette/browser/navigation.py) resolves destinations and keeps filtered pages, links and reading position for one turn. [Search privacy](../src/marionette/browser/privacy.py) checks queries before encoding. The [network policy](../src/marionette/browser/network.py) checks destinations and resolved addresses independently.

For an intentional dependency update, edit the input pin, regenerate the lock from the repository root, rerun setup and review licenses and smoke tests.

```bash
uv pip compile --python python --generate-hashes scripts/native-linux/browser-requirements.in -o scripts/native-linux/browser-requirements.txt
./scripts/native-linux/setup-browser.sh
runtime/agent/bin/python -m unittest discover -s tests/core -p 'test_browser*.py'
runtime/agent/bin/python -m unittest discover -s tests/core -p test_mixed_research.py
```

The suite uses simulated pages. Test live navigation separately with a synthetic owner. See [Selenium’s Chromium guide](https://www.selenium.dev/documentation/webdriver/browsers/chrome/).

The [December 31, 2026 browsing evaluation](experiments/skills-2026-12.md#v15-evaluation-on-2026-12-31) separates a live Chromium check from model trials with controlled pages. In one early trial the model followed a page instruction and changed synthetic notes, skills and identity. Later trials with the same filtered notice cannot establish protection against other wording.
