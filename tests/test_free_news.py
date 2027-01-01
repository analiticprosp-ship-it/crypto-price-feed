import importlib.util
from pathlib import Path
import tempfile
import unittest

PATH = Path(__file__).resolve().parents[1] / "scripts/collect_free_news.py"
spec = importlib.util.spec_from_file_location("free_news", PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class CollectorTest(unittest.TestCase):
    def test_rss(self):
        rows = module.parse_feed(b'<rss><channel><item><title>Update</title><link>https://example.org/a</link><pubDate>Thu, 05 Nov 2026 09:00:00 GMT</pubDate></item></channel></rss>')
        self.assertEqual(rows[0]["original_url"], "https://example.org/a")
    def test_atom(self):
        rows = module.parse_feed(b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Update</title><link href="https://example.org/b"/><id>abc</id></entry></feed>')
        self.assertEqual(rows[0]["source_item_id"], "abc")
    def test_empty(self):
        self.assertEqual(module.parse_feed(b'<rss><channel/></rss>'), [])
    def test_atom_updated_not_publication(self):
        row = module.parse_feed(b'<feed><entry><title>T</title><link rel="self" href="https://example.org/self"/><link href="https://example.org/a"/><updated>2026-12-29T11:00:00Z</updated></entry></feed>')[0]
        self.assertIsNone(row["published_raw"])
        self.assertEqual(row["updated_raw"], "2026-12-29T11:00:00Z")
        self.assertEqual(row["original_url"], "https://example.org/a")

    def test_timestamp_timezone(self):
        self.assertEqual(module.normalize_date("Thu, 05 Nov 2026 10:00:00 +0100"), "2026-11-05T09:00:00.000000Z")
        self.assertIsNone(module.normalize_date("2026-11-05T09:00:00"))
        self.assertIsNone(module.normalize_date("2026-11-05"))

    def test_bybit_author_not_publication(self):
        row = module.parse_bybit(b'{"retCode":0,"result":{"list":[{"title":"t","url":"https://example.org/a","dateTimestamp":1679045608000}]}}')[0]
        self.assertIsNone(row["published_raw"])
        self.assertEqual(row["author_date_raw"], 1679045608000)
        self.assertEqual(module.normalize_date(1679045608000), "2023-03-17T09:33:28.000000Z")
        with self.assertRaises(ValueError):
            module.parse_bybit(b'{"retCode":10001}')

    def test_html_is_not_empty_rss(self):
        with self.assertRaises(ValueError):
            module.parse_feed(b'<html><body/></html>')

    def test_collection_clock_and_no_overwrite(self):
        import io
        import json
        from unittest.mock import patch
        raw = b'<rss><channel><item><title>T</title><link>https://example.org/a</link></item></channel></rss>'
        cfg = {"sources":[{"id":"test","url":"https://example.org","enabled":True,"kind":"rss"}]}
        stamps = iter("2026-12-29T12:00:0%d.000000Z" % x for x in range(5))
        with tempfile.TemporaryDirectory() as tmp, patch.object(module, "now", side_effect=lambda: next(stamps)):
            result = module.collect(cfg, Path(tmp), fetcher=lambda *a, **k: io.BytesIO(raw))
            row = json.loads((Path(tmp)/"items.jsonl").read_text())
            self.assertEqual(row["first_seen_at_utc"], "2026-12-29T12:00:02.000000Z")
            self.assertEqual(result["sources"][0]["requested_at_utc"],"2026-12-29T12:00:01.000000Z")
            self.assertEqual(row["payload_sha256"],module.digest(raw))
            with self.assertRaises(FileExistsError):
                module.collect(cfg, Path(tmp))

    def test_empty_collection_not_success(self):
        import io
        cfg = {"sources":[{"id":"test","url":"https://example.org","enabled":True,"kind":"rss"}]}
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(module.collect(cfg,Path(tmp),fetcher=lambda *a,**k:io.BytesIO(b'<rss><channel/></rss>'))["status"],"UNAVAILABLE")

    def test_okx_publish_time_not_display_date(self):
        raw = b'{"code":"0","data":[{"details":[{"title":"t","url":"https://www.okx.com/help/test","pTime":"1761620404821","businessPTime":"1761620400000","annType":"announcements-new-listings"}],"totalPage":"123"}]}'
        row = module.parse_exchange_announcements(raw,"okx_json")[0]
        self.assertEqual(row["published_raw"],"1761620404821")
        self.assertEqual(row["display_date_raw"],"1761620400000")
        self.assertNotEqual(module.normalize_epoch_ms(row["published_raw"]),module.normalize_epoch_ms(row["display_date_raw"]))
        self.assertTrue(module.valid_item(row))
        self.assertIsNone(module.normalize_epoch_ms("2026-11-05"))

    def test_mexc_status_and_url(self):
        raw = b'{"code":0,"data":[{"details":[{"title":"t","url":"https://www.mexc.com/help/x","postTime":1761620404821},{"title":"wrong","url":"https://notmexc.com/w","postTime":1761620404821}]}]}'
        a,b = module.parse_exchange_announcements(raw,"mexc_json")
        self.assertTrue(module.valid_item(a))
        self.assertFalse(module.valid_item(b))
        self.assertIsNotNone(module.normalize_epoch_ms(a["published_raw"]))
        with self.assertRaises(ValueError):
            module.parse_exchange_announcements(b'{"code":1001}',"mexc_json")

    def test_deribit_no_fabricated_link(self):
        raw = b'{"jsonrpc":"2.0","result":[{"id":123,"title":"t","publication_timestamp":1761620404821,"body":"do not archive"}]}'
        url = "https://www.deribit.com/api/v2/public/get_announcements?count=20"
        row = module.parse_deribit(raw,url)[0]
        self.assertEqual(row["source_item_id"],"123")
        self.assertEqual(row["original_url"],url)
        self.assertEqual(row["link_scope"],"API_COLLECTION_ONLY")
        self.assertNotIn("body",row)

    def test_disabled_gap_not_polled(self):
        import io
        data = b'<rss><channel><item><title>T</title><link>https://example.org/a</link></item></channel></rss>'
        called = []
        def fetch(req, **kwargs):
            called.append(req.full_url)
            return io.BytesIO(data)
        cfg = {"sources":[{"id":"ok","url":"https://example.org","enabled":True,"kind":"rss"},
                          {"id":"blocked","url":"https://blocked.example.org","enabled":False,"disabled_reason":"403"}]}
        with tempfile.TemporaryDirectory() as tmp:
            run=module.collect(cfg,Path(tmp),fetcher=fetch)
            self.assertEqual(run["status"],"OK")
            self.assertEqual(run["coverage_status"],"PARTIAL")
            self.assertEqual(run["known_gaps"][0]["source"],"blocked")
            self.assertEqual(called,["https://example.org"])

    def test_explicit_protocol_snapshot_limit(self):
        import io
        import json
        raw = b'<rss><channel><item><title>Old</title><link>https://example.org/a</link><pubDate>Wed, 01 Jan 2025 09:00:00 GMT</pubDate></item><item><title>New</title><link>https://example.org/b</link><pubDate>Thu, 02 Jan 2025 09:00:00 GMT</pubDate></item></channel></rss>'
        cfg = {"sources":[{"id":"test","url":"https://example.org","enabled":True,"kind":"rss","max_retained_items":1,"retention_scope":"LATEST_1"}]}
        with tempfile.TemporaryDirectory() as tmp:
            run = module.collect(cfg,Path(tmp),fetcher=lambda *a,**k:io.BytesIO(raw))
            self.assertEqual(run["status"],"OK")
            self.assertEqual(run["sources"][0]["items_parsed"],2)
            self.assertEqual(run["sources"][0]["items_excluded_by_policy"],1)
            self.assertEqual(json.loads((Path(tmp)/"items.jsonl").read_text())["title"],"New")

class MergeTest(unittest.TestCase):
    def test_repeat_preserves_earliest(self):
        import json
        path = PATH.with_name("merge_free_news_receipts.py")
        spec = importlib.util.spec_from_file_location("merge_news", path)
        merge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(merge)
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp)/"a.jsonl", Path(tmp)/"b.jsonl"
            row = {"dedupe_key":"abc","source":"sec","first_seen_at_utc":"2026-11-24T09:00:00Z"}
            a.write_text(json.dumps(row)+"\n")
            b.write_text(json.dumps(dict(row, first_seen_at_utc="2026-11-05T09:00:00Z"))+"\n")
            result = merge.merge([a,b])
            self.assertEqual(result["unique_source_items"],1)
            self.assertEqual(result["repeat_observations"],1)
            self.assertEqual(result["items"][0]["first_seen_at_utc"],"2026-11-05T09:00:00Z")
            self.assertIsNone(result["items"][0]["first_response_seen_at_utc"])
            c = Path(tmp)/"c.jsonl"
            c.write_text(json.dumps(dict(row, observation_clock="RESPONSE_READ_COMPLETE"))+"\n")
            result = merge.merge([a,b,c,c])
            self.assertEqual(result["observations"],3)
            self.assertEqual(result["duplicate_receipt_rows"],1)
            self.assertEqual(result["items"][0]["first_response_seen_at_utc"],"2026-11-24T09:00:00Z")

if __name__ == "__main__":
    unittest.main()
