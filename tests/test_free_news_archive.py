import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import io
import os

ROOT=Path(__file__).resolve().parents[1]
def load_module(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/"scripts"/(name+".py"))
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
collector=load_module("collect_free_news")
archive=load_module("archive_free_news_poll")
RAW=b'<rss><channel><item><title>A</title><link>https://example.org/a</link><pubDate>Wed, 01 Jan 2025 09:00:00 GMT</pubDate></item><item><title>B</title><link>https://example.org/b</link></item></channel></rss>'
CFG={"sources":[{"id":"test","url":"https://example.org","enabled":True,"kind":"rss"}]}
SHA="a"*40

class ArchiveTest(unittest.TestCase):
    def make_poll(self,root,rid,raw=RAW):
        dest=root/rid
        with patch.dict(os.environ,{"GITHUB_RUN_ID":rid,"GITHUB_RUN_ATTEMPT":"1"}):
            collector.collect(CFG,dest,fetcher=lambda *a,**k:io.BytesIO(raw))
        return dest
    def test_roundtrip_dedup_and_immutability(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); out=root/"archive"
            p1=self.make_poll(root,"10")
            a=archive.archive(p1,out,SHA,"10","1","offline_test")
            self.assertEqual(a["new_snapshots"],1)
            original=[json.loads(x) for x in (p1/"items.jsonl").read_text().splitlines()]
            self.assertEqual(archive.restore(out/a["manifest"],out),original)
            self.assertEqual(archive.archive(p1,out,SHA,"10","1","offline_test")["new_snapshots"],0)
            p2=self.make_poll(root,"11")
            b=archive.archive(p2,out,SHA,"11","1","offline_test")
            self.assertEqual(b["new_snapshots"],0)
            self.assertEqual(len(list((out/"snapshots").rglob("*.json"))),1)
            self.assertEqual(len(list((out/"polls").rglob("*.json"))),2)
            with self.assertRaises(ValueError):
                archive.archive(p1,out,"b"*40,"10","1","offline_test")
    def test_changed_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); out=root/"archive"
            p1=self.make_poll(root,"10");p2=self.make_poll(root,"11",RAW.replace(b"<title>A</title>",b"<title>Changed</title>"))
            self.assertEqual(archive.archive(p1,out,SHA,"10","1","offline_test")["new_snapshots"],1)
            self.assertEqual(archive.archive(p2,out,SHA,"11","1","offline_test")["new_snapshots"],1)
    def test_bad_receipt_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); p=self.make_poll(root,"10")
            rows=[json.loads(x) for x in (p/"items.jsonl").read_text().splitlines()]
            rows[0]["payload_sha256"]="0"*64
            (p/"items.jsonl").write_text("".join(json.dumps(x)+"\n" for x in rows))
            with self.assertRaises(ValueError):
                archive.archive(p,root/"archive",SHA,"10","1","offline_test")
            self.assertFalse((root/"archive").exists())
    def test_unavailable_poll_archived(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);p=self.make_poll(root,"10",b'<rss><channel/></rss>')
            a=archive.archive(p,root/"archive",SHA,"10","1","offline_test")
            self.assertEqual(a["collection_status"],"UNAVAILABLE")
            self.assertEqual(archive.restore(root/"archive"/a["manifest"],root/"archive"),[])
if __name__=="__main__":
    unittest.main()
