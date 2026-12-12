# Web intelligence

Phase 06, with keyless search from CP-038. Playwright, Browser Use, and Crawl4AI are not installed.

Search providers:
- **Brave** needs a paid key (`THANOS_BRAVE_SEARCH_API_KEY`).
- **DuckDuckGo Lite, Wikipedia and OpenAlex** need no key. A server turns them on with `THANOS_WEB_SEARCH_PROVIDERS` (for example `duckduckgo,wikipedia,openalex`). The phone build turns on all three, in that order.

No live Brave call is recorded.

## What runs

- **Not configured.** With no key and no keyless provider, `POST /api/v1/web/search` returns HTTP 409 `search_not_configured` and an empty body of hits.
- **Fallback router** (`ai/web/search.py` `SearchRouter`). It tries Brave first when a key is set, then the keyless providers in their configured order.
  - A provider that fails is skipped. So is one that answers 429 or asks for a human check (DuckDuckGo's "anomaly" page). It stays skipped for the wait it asked for (`Retry-After`), or 60 s, at most 15 minutes, and the next provider answers.
  - The answer names the provider that gave it. `fallback` lists every provider skipped, with its code.
  - An empty answer moves on to the next provider. If nothing better comes back, the empty answer is returned.
  - When every provider is rate limited, the API answers 429 `search_rate_limited` with `Retry-After`.
  - Nothing is invented when every provider fails.
- **Brave adapter.** It normalizes `https` results only. It was tested with a mocked response, not the live API.
- **DuckDuckGo Lite.** It sends one POST to `lite.duckduckgo.com` with a plain, fixed User-Agent that carries no user or project detail.
  - Redirect-wrapped links (`/l/?uddg=`) are unwrapped.
  - DuckDuckGo's own pages are dropped.
  - A human check is reported as `search_blocked` (503), never read as "no results". THANOS does not try to get around it: no rotating User-Agents and no CAPTCHA solving.
- **Wikipedia** (`list=search`, language `THANOS_WEB_SEARCH_WIKIPEDIA_LANG`) and **OpenAlex** (scholarly works; DOI first, abstract rebuilt from its inverted index, `result_type` `scholarly`) are read with their public JSON APIs.
- **Health and research runs.** `GET /api/v1/web/health` lists the providers in order, each with its remaining cooldown, plus `searches_per_hour`. A research run records which provider answered and the fallback list.
- **Live checks from this cloud container on 2026-12-11.** Their outcomes varied:
  - DuckDuckGo returned 5 real hits once and a human check another time.
  - Wikipedia answered 429 (shared address).
  - OpenAlex answered 200.
  - Nothing was run on a phone. A phone's own address may fare differently.
- `fetch_page` reads one public URL with `httpx`. Redirects are refused. Hosts that are private, loopback, link-local, or that resolve to those addresses are refused before the page request. `robots.txt` disallow is honored. A robots response other than 200, 404, or 410 refuses the fetch.
- The TCP connection goes to the address that passed the public check. httpx does not resolve the name again, so a DNS answer that changes after the check (rebinding) is not reached. TLS still verifies the certificate against the hostname. The fetch client ignores `HTTPS_PROXY`, because a proxy would resolve the name itself.
- At most 200 000 bytes of a body are read. Unreachable hosts return `fetch_failed` (502) and slow hosts `fetch_timeout` (504), not a 500. The robots request keeps the URL's port.
- Search allows `THANOS_WEB_SEARCH_PER_HOUR` provider calls per owner per hour: 10 by default, 60 on the phone. Cached answers do not count. The refusal says when to retry, in the message and in `Retry-After`.
- HTML extraction drops `script` and `style`. PDF and office files return `extraction_unsupported`.
- A research run with no provider is `blocked`. The report says no page was inspected and cites nothing.
- Two evidence rows with the same `claim_key` and different hashes are both kept.
- `form.submit` stays unexecuted after approval. `captcha.bypass` is denied. `page.click` returns `playwright_not_installed`.
- `browser.navigate` stays denied on the agent tool gateway. `web.fetch` is the HTTP read tool.
- GitHub lookup reads the public repository JSON only. `executed` is false.
- Monitors compare hashes when `check` is called. There is no background poller.

## What does not run

Query rewriting by a model, multi-page crawl, screenshots, form filling, PDF text, and report translation. Retrieved text is `trust=external` and `verification=untested`. It is not written into a system prompt.
