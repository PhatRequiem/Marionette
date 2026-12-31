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

The [browsing skill](../skills/foundational/chromium-browser/SKILL.md) directs Nette to finish relevant local checks before the first browser call, distinguish local observations from published specifications and cite the final URLs of supporting pages. These are model instructions. Check citations against the source before relying on them.

## What leaves the machine

- A model call can initiate browsing without a second confirmation. Nette can choose her own terms for Bing and BBC searches, including words absent from the request. General news opens BBC News. Queries are limited to 160 characters with up to 24 characters per word. The tool normalizes Unicode and spacing while preserving case, quotes, versions, underscores and technical names like `Qwen/Qwen3.5-9B`. It accepts `site:` with a public hostname and simple `filetype:`, `intitle:` and `inurl:` terms. Search providers decide how to interpret these operators. Full URLs belong in open.
- Before either search, local checks reject common email, address, phone, credential and identifier patterns. They also check sender name and ID components, private skill name hints supplied on this turn, three-word sequences in the current contact notes and scratchpads, and recognizable credential and handle values in the request, those notes and active user history. Rejected queries return a generic error without contacting the provider. Local diagnostics may still include proposed tool arguments. These checks can reject harmless phrases and miss unlabeled secrets, paraphrases or sensitive facts. Avoid private queries and URLs with tokens.
- The tool can open a supplied HTTPS URL or follow a numbered HTTPS link from this turn. Sites, redirects and third-party resources see normal browser requests including the public IP. DNS uses the system resolver. The tool offers no form filling, uploads, sign-in, arbitrary scripts or clicks. Pages run their own JavaScript and requests can have side effects.
- Each visit starts a new sandboxed incognito Chromium with separate home and profile under `data/browser/`. No personal browser session is attached. Downloads are denied. IPC uses a short private directory under `/tmp`. Normal cleanup removes both directories. A crash or forced shutdown may leave files there. Conversation records and retained diagnostics can still contain URLs, queries and page excerpts under the [existing retention policy](log-retention.md).
- A short-lived loopback CONNECT proxy checks public hostnames and all resolved addresses, then connects to a validated address on port 443. Chromium is configured to proxy loopback too and block direct DNS resolution, HTTP, local files and FTP. This is application-level filtering, not OS network isolation. See [Chromium proxy behavior](https://chromium.googlesource.com/chromium/src/+/HEAD/net/docs/proxy.md) and [ChromeDriver security](https://developer.chrome.com/docs/chromedriver/security-considerations).
- Rendered text and links are untrusted. Once the browser is called, the coordinator blocks local tool execution for the rest of the turn. Review answers and citations before relying on them. The tool keeps up to 60,000 characters from the current page, serves 4,000 at a time with up to 15 links, and supports find and more. Each visit has a 30-second timeout. The browser has no per-turn visit or call cap. The [agent loop and context limits](qwen-agent.md) still apply. After browsing starts, the final available model request is reserved for an answer. A long research session can still exceed the context budget before reaching that request. A new message starts without previous link numbers or page state.

## Maintenance

For an intentional dependency update, edit the input pin, regenerate the lock from the repository root, rerun setup and review licenses and smoke tests.

```bash
uv pip compile --python python --generate-hashes scripts/native-linux/browser-requirements.in -o scripts/native-linux/browser-requirements.txt
./scripts/native-linux/setup-browser.sh
runtime/agent/bin/python -m unittest discover -s tests/core -p test_browser.py
```

The suite uses simulated pages. Test live navigation separately with a synthetic owner. See [Selenium’s Chromium guide](https://www.selenium.dev/documentation/webdriver/browsers/chrome/).
