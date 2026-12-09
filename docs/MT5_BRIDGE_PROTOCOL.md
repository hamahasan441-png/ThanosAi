# MT5 bridge protocol `thanos.mt5/1`

Phase 13. Read-only telemetry from a MetaTrader 5 terminal to the local backend.

The protocol has **no order message**. The Expert Advisor
`research/trading/mql5/ThanosBridge.mq5` contains no trade call: no `OrderSend`, no
`OrderSendAsync`, no `CTrade`, and no position or order modification.
`backend/tests/test_phase13.py` checks this on every run. Live trading is
hard-disabled elsewhere too: the settings validator refuses
`THANOS_LIVE_TRADING_ENABLED=true`.

**Verification status.** The EA has not been compiled in MetaEditor, and it has not been
run against a real terminal: neither tool exists in this environment. The Python side of
the protocol is tested with signed messages built by the tests.

## Transport

- **Who sends.** The EA sends `POST /api/v1/trading/mt5/bridge` with a JSON body, using
  MQL5 `WebRequest`. The terminal must list the backend origin under
  *Tools > Options > Expert Advisors > Allow WebRequest*.
- **Signature v2 (Phase 14, the default).**
  - Header: `X-Thanos-Signature: v2 kid=<key id>,ts=<unix seconds>,nonce=<16-64 chars>,sig=<hex>`.
  - `sig` is HMAC-SHA256(key secret, `"v2\n" + kid + "\n" + ts + "\n" + nonce + "\n" + sha256_hex(raw body)`).
- **Keys** are issued per terminal by `POST /api/v1/security/mt5/keys`, which needs `trading:mt5_admin` (administrator or owner).
  - The secret is shown once, then stored encrypted with `THANOS_SECRET_KEYS`.
  - Each key is bound to one `terminal_id`, expires, and can be revoked (`POST /api/v1/security/mt5/keys/{kid}/revoke`).
- **Refusals.** A message is refused when:
  - `ts` is outside `THANOS_MT5_SIGNATURE_WINDOW_SECONDS` (default 120);
  - the nonce was already used with that key;
  - the key is revoked or expired;
  - the envelope's `terminal_id` is not the key's terminal (`terminal_mismatch`).

  Each refusal is a security event, and replays and repeated bad signatures open incidents (`docs/PHASE14_INCIDENT_RESPONSE.md`).
- **EA inputs.** The EA takes `InpKeyId` and `InpSecret`. The secret is never printed.
- **Legacy v1.** The Phase 13 scheme (the lowercase hex of HMAC-SHA256(`THANOS_MT5_BRIDGE_SECRET`, raw body)) is refused unless `THANOS_MT5_LEGACY_V1=true`, which production refuses at startup.
  - The secret is never returned by the API and never logged.
  - With neither v2 keys nor an enabled v1 secret, the bridge refuses every message.
- **Keep it local.** Keep the backend on loopback or a trusted LAN. Do not expose the
  bridge route or the terminal to the public internet.
- **Ports (unverified).** Some MT5 builds may refuse `WebRequest` to ports other than
  80/443. If this happens, put a loopback reverse proxy on port 80.

## Envelope

```json
{
  "protocol": "thanos.mt5/1",
  "terminal_id": "mt5-main",
  "session_id": "s65f0c1a20b3f",
  "message_id": "s65f0c1a20b3f-17",
  "seq": 17,
  "kind": "quotes",
  "sent_at_ms": 1733740000123,
  "correlation_id": "r0f3c...",
  "payload": {}
}
```

| Field | Rule |
|---|---|
| `terminal_id`, `session_id`, `message_id` | `[A-Za-z0-9_.:-]{1,64}` |
| `seq` | Positive integer. It increases within a session; `hello` starts a session. |
| `kind` | One of `hello`, `heartbeat`, `account`, `symbols`, `positions`, `orders`, `quotes`, `bars`, `ticks`, `depth`, `error`. |
| `sent_at_ms` | Terminal clock, in UTC ms. It is used for the clock check. |
| `correlation_id` | Present when the message answers a backend request. |

The body is at most 1,000,000 bytes.

## Rules applied by the backend (`research/trading/mt5.py`)

1. **Rejected outright.** A message is refused when:
   - it has a bad or missing signature;
   - its body is too large;
   - it is not JSON;
   - its envelope is invalid;
   - it uses another protocol version.
2. **Pairing.** `hello` registers the terminal and its session. Other kinds are refused
   until an operator pairs the terminal. Pairing is allowed only from a trusted address:
   `POST /api/v1/trading/mt5/connect`.
3. **Session.** A message whose session is not the latest `hello`'s is refused with
   `unknown_session`.
4. **Duplicates.** A `message_id` seen before is not applied again; it is counted.
5. **Out of order.** A `seq` at or below the last applied one is recorded as
   `out_of_order` and is not applied. A jump in `seq` is applied, and the missing count
   is added to `gaps`.
6. **Malformed payload.** The message is recorded as `rejected`, and its seq is consumed.
   This covers, for example:
   - a bar with a missing price;
   - `high` below `open` or `close`;
   - duplicate bar times;
   - `ask` below `bid`.
7. **Clock check.** The clock is suspect when `|server_now - sent_at_ms|` is over 5 s.
   The terminal view shows `clock_suspect`.
8. **Field quality.**
   - Every stored field carries its source time.
   - Reads label each field `fresh`, `stale` (older than `THANOS_MT5_STALE_SECONDS`)
     or `unavailable`.
   - A missing field is `null`, never zero.
9. **Connection state.** A terminal is `stale` when no message arrives within the
   heartbeat timeout, and `disconnected` after ten timeouts.

### Replies

- **Success.** The backend answers `200` with:

  ```json
  {"status": "accepted|duplicate|out_of_order", "protocol": "thanos.mt5/1",
   "server_time_ms": 0, "paired": true, "requests": []}
  ```

- **Refusals.** A refusal is a `4xx` with
  `{"error": {"code": "bad_signature|not_paired|unknown_session|malformed|...", "message": "..."}}`.

## Requests (backend to EA)

A trusted operator can queue read-only requests with
`POST /api/v1/trading/mt5/requests`:

| type | params | EA answer kind |
|---|---|---|
| `bars` | `symbol`, `timeframe` (M1..D1), `count` ≤ 5000 | `bars` (closed bars only) |
| `ticks` | `symbol`, `count` ≤ 2000 | `ticks` |
| `symbol` | `symbol` | `symbols` |
| `depth` | `symbol` | `depth` |

Any other request type is refused by the backend and ignored by the EA.

## Data semantics

- **Volume.** `tick_volume` is the number of price changes in the bar, not traded
  volume. `real_volume` is sent only when the broker provides it; otherwise it is `null`.
- **Depth.** Depth is this broker's displayed book, not the whole market's order flow.
- **Times.** MT5 stamps bars and ticks in broker server time. The EA converts them to UTC
  with the current offset (`TimeTradeServer() - TimeGMT()`, rounded to 15 minutes) and
  sends `time_basis: "utc"` with `server_utc_offset_s`.
  - Bars from before a daylight-saving change can be an hour off.
  - The backend stores `time_basis: "utc_from_current_server_offset"`, or `"unknown"`
    when the EA did not say.
- **Identifying details.**
  - The login number is not sent: `login_hash` is HMAC(secret, login).
  - The terminal path is not sent either: `path_hash` is HMAC(secret, path), truncated.
- **Margin level.** `margin_level` is `null` when no margin is used. MT5 reports 0 % in
  that case, which would read as a margin call.

## Capability levels

The bridge can provide these capability levels:
- `OHLC`;
- `OHLCV`, with tick volume only and labelled as such;
- `TICK`;
- `BID_ASK`;
- `SPREAD`;
- `BROKER_MARKET_DEPTH`.

It never provides `ORDER_FLOW`, and a lower level is never promoted to a higher one
(`research/trading/capabilities.py`).
