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
