# Web intelligence

Phase 06. Playwright, Browser Use, and Crawl4AI are not installed. No search provider is configured unless `THANOS_BRAVE_SEARCH_API_KEY` is set, and no live Brave call is recorded.

## What runs

- `POST /api/v1/web/search` returns HTTP 409 `search_not_configured` and an empty body of hits when the key is absent.
- The Brave adapter normalizes `https` results only. It was tested with a mocked response, not the live API.
- `fetch_page` reads one public URL with `httpx`. Redirects are refused. Hosts that are private, loopback, link-local, or that resolve to those addresses are refused before the page request. `robots.txt` disallow is honored. A robots response other than 200, 404, or 410 refuses the fetch.
- The TCP connection goes to the address that passed the public check. httpx does not resolve the name again, so a DNS answer that changes after the check (rebinding) is not reached. TLS still verifies the certificate against the hostname. The fetch client ignores `HTTPS_PROXY`, because a proxy would resolve the name itself.
- At most 200 000 bytes of a body are read. Unreachable hosts return `fetch_failed` (502) and slow hosts `fetch_timeout` (504), not a 500. The robots request keeps the URL's port.
- Search allows 10 provider calls per owner per hour. Cached answers do not count.
- HTML extraction drops `script` and `style`. PDF and office files return `extraction_unsupported`.
- A research run with no provider is `blocked`. The report says no page was inspected and cites nothing.
- Two evidence rows with the same `claim_key` and different hashes are both kept.
- `form.submit` stays unexecuted after approval. `captcha.bypass` is denied. `page.click` returns `playwright_not_installed`.
- `browser.navigate` stays denied on the agent tool gateway. `web.fetch` is the HTTP read tool.
- GitHub lookup reads the public repository JSON only. `executed` is false.
- Monitors compare hashes when `check` is called. There is no background poller.

## What does not run

Query rewriting by a model, multi-page crawl, screenshots, form filling, PDF text, and report translation. Retrieved text is `trust=external` and `verification=untested`. It is not written into a system prompt.
