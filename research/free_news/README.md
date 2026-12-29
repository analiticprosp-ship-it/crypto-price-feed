# Free news SHADOW ingestion v1.1

Research-only pilot for issue #160. No paid CryptoPanic token, production trading, NAV, P&L or detector scoring changes.

SEC and Federal Reserve feeds returned 25 and 20 items respectively in the Nov 24 2026 run 45368107271 (four passing tests). Old artifacts are no longer listed; do not reconstruct prior first-seen observations from publication timestamps. New candidate sources: ECB official press RSS and Bybit public announcements API; successful collection must be demonstrated by current receipts. Bybit only covers the requested first page, not all announcements. CFTC RSS is temporarily disabled per its official RSS page; monitor manually until reenabled.

Run: `python scripts/collect_free_news.py --output /tmp/free-news-receipts/round1`.
Tests: `python -m unittest discover -s tests -p test_free_news.py`.
Workflow: PR/manual validation, two separate rounds with 15-second pause, merge and upload uniquely named artifacts for up to 90 days (subject to repository policy). This is not a permanent archive or recurring automatic schedule. If any source is incomplete, the run fails visibly while partial receipts are uploaded.

## Timing contract

- `published_raw` and `updated_raw` preserve source claims separately. Only explicit timezones or epoch milliseconds normalize. Bybit author date is not a publication timestamp; `publishTime` is separate and can be missing.
- `first_seen_at_utc` in v1.1 means the time the whole response was read, not true earliest public availability. v1.0 pre-request timestamps are legacy and not accepted for causal market joins. `first_response_seen_at_utc` in the ledger uses only v1.1 response-clock records.
- Receipt hashes identify payloads, not verification of the truth of the headline. Store all observed versions; dedupe by source+ID; identical receipt rows are ignored, and cross-source events require independent entity resolution.
- Empty responses, invalid items, and network failures are explicit. Feed windows can roll over between polls. Count raw and unique source items separately; do not infer missing history.

Next gates: retain immutable run files outside artifact expiration with a controlled archive and access review; verify actual source coverage; then schedule on default branch only after approval and test PIT market-response joins in SHADOW. No signal acceptance.

## 2026-12-29 real validation

Run 52574396613, commit 0ca29e5671c7b03621c8a4d473922550a7e0e476: ten passing tests; 2 rounds, 120 observations, 60 distinct source keys, 60 repeat observations, all 60 response-clock records. SEC 25, Fed 20, ECB 15 per round. Bybit public API returned 403 in both rounds; no bypass attempted. Overall PARTIAL. Original artifact 18166692950 verified byte-for-byte, then archived in isolated branch research/free-news-receipt-archive (commit 92a78c29a15086c74f2d678b048a315e86cd3c3d). Archive is manual, not a confirmed automatic pipeline.

Next candidates: Coinbase and Kraken's officially advertised status Atom feeds. These are operational incident sources (withdrawals, deposits, trading, API interruptions), not comprehensive crypto-market news. Atom updates remain separate from publication; an incident feed alone is not evidence that a specific asset is affected or a market event is causally attributed. Bybit remains visibly unavailable, not replaced by different exchanges.

## v1.2 source extension

Existing project providers MEXC, OKX, Deribit and The Block are candidate news adapters, independent of their existing price/research usage. Probe MEXC and OKX documented announcement APIs (page 1 only); Deribit public announcement method (stable ID, API collection link, not an item URL); CoinDesk, The Block and Cointelegraph RSS as secondary discovery sources; Ethereum Foundation and Bitcoin Core as first-party protocol sources. Archive only titles, source keys, URLs and time/receipt metadata, not articles or announcement bodies. Media headlines never establish a fact independently.

Bybit disabled after four HTTP 403 responses, no automated bypass. Binance official stream needs credentials; none used; CFTC RSS disabled by provider. Disabled sources are explicitly listed in known_gaps and coverage_status stays PARTIAL even when all enabled probes pass. Verify the actual response before changing any candidate status. Public API results may be regional, page-limited, or delayed. Retain OKX actual pTime separately from businessPTime. MEXC postTime is source-claimed. Deribit collection URL is not equivalent to a stable article link. 

## v1.3 forward-poll configuration

Real run 52582837421 proved 12 reachable sources: 994 source keys and 1,988 observations (780 protocol-history keys). 14/14 tests passed. The two-round MEXC response did not decode as JSON; no access restriction or exact cause inferred. Disable it for routine polling and retain as known gap. Bybit, Binance and CFTC remain explicitly listed as gaps. Combined three-run archive contains 2,328 observations and 994 unique keys; original artifact SHA verified and stored in archive commit eebf4a9128ec7c17175aa83c5276ff8017c3c280.

For forward sampling, retain latest 50 qualifying records per protocol feed by normalized source-time order, not all 780 historical rows every time. Both original counts and intentionally excluded counts stay in receipts; full bootstrap has already been archived. This is a bounded polling window and can miss events or revisions outside the window. No historical point-in-time inference from bootstrap and no recurring trigger activated.
