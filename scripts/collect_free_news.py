#!/usr/bin/env python3
"""Research-only RSS/Atom and public announcements ingestion."""
import argparse
import datetime as dt
from email.utils import parsedate_to_datetime
import hashlib
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
UTC = dt.timezone.utc

def utc_string(value):
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")

def now():
    return utc_string(dt.datetime.now(UTC))

def digest(data):
    return hashlib.sha256(data).hexdigest()

def normalize_date(value):
    """Only explicit timezone/epoch milliseconds; never infer missing timezones."""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, int) and not isinstance(value, bool):
            if not 10**12 <= value < 10**13:
                return None
            return utc_string(dt.datetime.fromtimestamp(value / 1000, UTC))
        if not isinstance(value, str):
            return None
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            parsed = parsedate_to_datetime(value)
        return utc_string(parsed) if parsed.tzinfo is not None else None
    except (ValueError, TypeError, OverflowError, OSError):
        return None

def tagname(tag):
    return tag.rsplit("}", 1)[-1].lower()

def children_text(node, name):
    for child in node:
        if tagname(child.tag) == name:
            return (child.text or "").strip()
    return ""

def parse_feed(raw):
    root = ET.fromstring(raw)
    if tagname(root.tag) not in ("rss", "feed", "rdf"):
        raise ValueError("unexpected RSS/Atom root")
    if tagname(root.tag) == "rss" and not any(tagname(n.tag) == "channel" for n in root):
        raise ValueError("RSS channel missing")
    result = []
    for node in root.iter():
        if tagname(node.tag) not in ("item", "entry"):
            continue
        link = children_text(node, "link")
        if not link:
            for child in node:
                if (tagname(child.tag) == "link" and child.attrib.get("href")
                        and child.attrib.get("rel", "alternate") == "alternate"):
                    link = child.attrib["href"]
                    break
        result.append({"title": children_text(node, "title"),
                       "original_url": link,
                       "published_raw": children_text(node, "pubdate") or children_text(node, "published") or None,
                       "updated_raw": children_text(node, "updated") or None,
                       "source_item_id": children_text(node, "guid") or children_text(node, "id") or link})
    return result

def parse_bybit(raw):
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("retCode") != 0:
        raise ValueError("Bybit API unsuccessful")
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("list"), list):
        raise ValueError("Bybit response missing result.list")
    rows = []
    for item in result["list"]:
        if not isinstance(item, dict):
            raise ValueError("Bybit announcement malformed")
        rows.append({"title": item.get("title"), "original_url": item.get("url"),
                     "source_item_id": item.get("url"),
                     "published_raw": item.get("publishTime"),
                     "updated_raw": None,
                     "author_date_raw": item.get("dateTimestamp"),
                     "announcement_type": (item.get("type") or {}).get("key"),
                     "tags": item.get("tags", [])})
    return rows

def valid_item(item):
    return (isinstance(item["title"], str) and bool(item["title"].strip())
            and isinstance(item["original_url"], str)
            and urlsplit(item["original_url"]).scheme == "https"
            and bool(urlsplit(item["original_url"]).hostname))

def collect(config, output, fetcher=None):
    output.mkdir(parents=True, exist_ok=True)
    if (output / "run.json").exists() or (output / "items.jsonl").exists():
        raise FileExistsError("refusing to overwrite receipts")
    fetcher = fetcher or urllib.request.urlopen
    started = now()
    run_id = started.replace(":", "").replace("-", "").replace(".", "")
    records, receipts = [], []
    for source in config["sources"]:
        if not source.get("enabled", False):
            continue
        requested = now()
        observed = None
        status, error, payload_hash = "OK", None, None
        items, source_records = [], []
        try:
            req = urllib.request.Request(source["url"], headers={"User-Agent": "CryptoPortfolioResearchNews/1.1 (public research; contact via GitHub)", "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, application/json"})
            with fetcher(req, timeout=15) as response:
                raw = response.read(2_000_001)
                observed = now()
                if len(raw) > 2_000_000:
                    raise ValueError("feed exceeds 2 MB")
            payload_hash = digest(raw)
            items = parse_bybit(raw) if source["kind"] == "bybit_json" else parse_feed(raw)
            for item in items:
                if not valid_item(item):
                    continue
                key = digest((source["id"] + "|" + (item["source_item_id"] or item["original_url"])).encode())
                published = normalize_date(item["published_raw"])
                quality = ("SOURCE_CLAIMED_UTC" if published else
                           "PUBLISHED_UNPARSEABLE" if item["published_raw"] else "PUBLISHED_MISSING")
                if published and published > observed:
                    quality = "SOURCE_CLAIM_AFTER_OBSERVATION"
                source_records.append({"schema_version":"1.1","run_id":run_id,
                    "source":source["id"],"category":source.get("category"),"dedupe_key":key,
                    **item,"published_at_utc":published,"updated_at_utc":normalize_date(item["updated_raw"]),
                    "first_seen_at_utc":observed,"collected_at_utc":now(),"payload_sha256":payload_hash,
                    "observation_clock":"RESPONSE_READ_COMPLETE","time_quality":quality,"research_only":True})
            if not source_records:
                status = "EMPTY_OR_NO_VALID_ITEMS"
            elif len(source_records) != len(items):
                status = "PARTIAL_ITEMS"
        except (urllib.error.URLError, ET.ParseError, ValueError, OSError, TypeError, AttributeError) as exc:
            status = "UNAVAILABLE"
            error = type(exc).__name__ + ": " + str(exc)[:250]
            source_records = []
        records.extend(source_records)
        receipts.append({"source":source["id"],"url":source["url"],"status":status,"error":error,
                         "payload_sha256":payload_hash,"items_parsed":len(items),
                         "items_retained":len(source_records),"requested_at_utc":requested,
                         "observed_at_utc":observed})
    status = ("OK" if receipts and all(r["status"]=="OK" for r in receipts) else
              "PARTIAL" if records else "UNAVAILABLE")
    run = {"schema_version":"1.1","run_id":run_id,"fetch_started_at_utc":started,
           "fetch_completed_at_utc":now(),"status":status,"sources":receipts,
           "record_count":len(records),"github_run_id":os.environ.get("GITHUB_RUN_ID"),
           "github_run_attempt":os.environ.get("GITHUB_RUN_ATTEMPT"),"research_only":True}
    (output / "run.json").write_text(json.dumps(run,ensure_ascii=False,indent=2)+"\n")
    (output / "items.jsonl").write_text("".join(json.dumps(x,ensure_ascii=False)+"\n" for x in records))
    print(json.dumps({"status":status,"record_count":len(records),"receipts":receipts}))
    return run

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources",default=str(ROOT / "research/free_news/sources.json"))
    parser.add_argument("--output",default=str(ROOT / "research/free_news/out"))
    args = parser.parse_args()
    result = collect(json.loads(Path(args.sources).read_text()),Path(args.output))
    sys.exit(0 if result["status"]=="OK" else 2)
