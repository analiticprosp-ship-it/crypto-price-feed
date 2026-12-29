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

def normalize_epoch_ms(value):
    """JSON API millisecond fields may be documented as integers or decimal strings."""
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) == 13:
        value = int(value)
    return normalize_date(value) if isinstance(value, int) and not isinstance(value, bool) else None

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

def parse_exchange_announcements(raw, kind):
    """Documented OKX/MEXC page structure. No account data or authentication."""
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("code") not in (0, "0"):
        raise ValueError(f"{kind} unsuccessful or missing success code")
    groups = payload.get("data")
    if not isinstance(groups, list) or not groups:
        raise ValueError(f"{kind} missing data")
    rows = []
    domain = "okx.com" if kind == "okx_json" else "mexc.com"
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("details"), list):
            raise ValueError(f"{kind} missing details")
        for item in group["details"]:
            if not isinstance(item, dict):
                raise ValueError(f"{kind} malformed item")
            url = item.get("url")
            host = urlsplit(url).hostname if isinstance(url, str) else None
            if host and not (host == domain or host.endswith("." + domain)):
                # Retain this as a rejected row in the parsed-count denominator.
                url = None
            rows.append({"title":item.get("title"),"original_url":url,
                         "source_item_id":url,"published_raw":item.get("pTime" if kind == "okx_json" else "postTime"),
                         "published_format":"EPOCH_MS","updated_raw":None,
                         "display_date_raw":item.get("businessPTime") if kind == "okx_json" else None,
                         "announcement_type":item.get("annType"),"language":item.get("language"),
                         "total_pages_claimed":group.get("totalPage"),"link_scope":"ITEM"})
    return rows

def parse_deribit(raw, collection_url):
    """Public announcement API has stable IDs but no per-item URL in its schema."""
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("error") or not isinstance(payload.get("result"), list):
        raise ValueError("Deribit unsuccessful or missing result")
    rows = []
    for item in payload["result"]:
        if not isinstance(item, dict):
            raise ValueError("Deribit malformed item")
        ident = item.get("id")
        valid_id = isinstance(ident, (int, str)) and not isinstance(ident, bool) and bool(str(ident).strip())
        rows.append({"title":item.get("title"),"original_url":collection_url if valid_id else None,
                     "source_item_id":str(ident) if valid_id else None,
                     "published_raw":item.get("publication_timestamp"),"published_format":"EPOCH_MS",
                     "updated_raw":None,"important":item.get("important"),"link_scope":"API_COLLECTION_ONLY"})
    return rows

def parse_payload(raw, source):
    kind = source["kind"]
    if kind == "bybit_json":
        return parse_bybit(raw)
    if kind in ("okx_json", "mexc_json"):
        return parse_exchange_announcements(raw, kind)
    if kind == "deribit_json":
        return parse_deribit(raw, source["url"])
    if kind in ("rss", "atom"):
        return parse_feed(raw)
    raise ValueError(f"unsupported source kind: {kind}")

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
    records, receipts, known_gaps = [], [], []
    for source in config["sources"]:
        if not source.get("enabled", False):
            known_gaps.append({"source":source["id"],"status":"NOT_POLLED_KNOWN_GAP",
                               "reason":source.get("disabled_reason","DISABLED"),
                               "url":source.get("url")})
            continue
        requested = now()
        observed = None
        status, error, payload_hash = "OK", None, None
        items, source_records = [], []
        excluded_by_policy = 0
        try:
            req = urllib.request.Request(source["url"], headers={"User-Agent": "CryptoPortfolioResearchNews/1.3 (public research; contact via GitHub)", "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, application/json", "Accept-Language":"en-US"})
            with fetcher(req, timeout=15) as response:
                raw = response.read(2_000_001)
                observed = now()
                if len(raw) > 2_000_000:
                    raise ValueError("feed exceeds 2 MB")
            payload_hash = digest(raw)
            items = parse_payload(raw, source)
            for item in items:
                if not valid_item(item):
                    continue
                key = digest((source["id"] + "|" + (item["source_item_id"] or item["original_url"])).encode())
                published = (normalize_epoch_ms(item["published_raw"]) if item.get("published_format") == "EPOCH_MS"
                             else normalize_date(item["published_raw"]))
                quality = ("SOURCE_CLAIMED_UTC" if published else
                           "PUBLISHED_UNPARSEABLE" if item["published_raw"] else "PUBLISHED_MISSING")
                if published and published > observed:
                    quality = "SOURCE_CLAIM_AFTER_OBSERVATION"
                source_records.append({"schema_version":"1.3","run_id":run_id,
                    "source":source["id"],"category":source.get("category"),"source_class":source.get("source_class","PRIMARY"),"dedupe_key":key,
                    **item,"published_at_utc":published,"updated_at_utc":normalize_date(item["updated_raw"]),
                    "first_seen_at_utc":observed,"collected_at_utc":now(),"payload_sha256":payload_hash,
                    "observation_clock":"RESPONSE_READ_COMPLETE","time_quality":quality,"research_only":True})
            if not source_records:
                status = "EMPTY_OR_NO_VALID_ITEMS"
            elif len(source_records) != len(items):
                status = "PARTIAL_ITEMS"
            limit = source.get("max_retained_items")
            if limit is not None:
                if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
                    raise ValueError("invalid max_retained_items")
                # Only a bounded forward-poll snapshot, not an asserted full history.
                def recent_key(row):
                    dates = [v for v in (row["published_at_utc"],row["updated_at_utc"]) if v and v <= observed]
                    return (max(dates,default=""),row["dedupe_key"])
                excluded_by_policy = max(0,len(source_records)-limit)
                source_records = sorted(source_records,key=recent_key,reverse=True)[:limit]
        except (urllib.error.URLError, ET.ParseError, ValueError, OSError, TypeError, AttributeError) as exc:
            status = "UNAVAILABLE"
            error = type(exc).__name__ + ": " + str(exc)[:250]
            source_records = []
        records.extend(source_records)
        receipts.append({"source":source["id"],"url":source["url"],"status":status,"error":error,
                         "payload_sha256":payload_hash,"items_parsed":len(items),
                         "items_retained":len(source_records),"items_excluded_by_policy":excluded_by_policy,
                         "retention_scope":source.get("retention_scope","FULL_PARSED_RESPONSE"),"requested_at_utc":requested,
                         "observed_at_utc":observed})
    status = ("OK" if receipts and all(r["status"]=="OK" for r in receipts) else
              "PARTIAL" if records else "UNAVAILABLE")
    run = {"schema_version":"1.3","run_id":run_id,"fetch_started_at_utc":started,
           "fetch_completed_at_utc":now(),"status":status,"sources":receipts,
           "coverage_status":"PARTIAL" if known_gaps or status != "OK" else "OK",
           "known_gaps":known_gaps,
           "record_count":len(records),"github_run_id":os.environ.get("GITHUB_RUN_ID"),
           "github_run_attempt":os.environ.get("GITHUB_RUN_ATTEMPT"),"research_only":True}
    (output / "run.json").write_text(json.dumps(run,ensure_ascii=False,indent=2)+"\n")
    (output / "items.jsonl").write_text("".join(json.dumps(x,ensure_ascii=False)+"\n" for x in records))
    print(json.dumps({"status":status,"coverage_status":run["coverage_status"],"record_count":len(records),"receipts":receipts,"known_gaps":known_gaps}))
    return run

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources",default=str(ROOT / "research/free_news/sources.json"))
    parser.add_argument("--output",default=str(ROOT / "research/free_news/out"))
    args = parser.parse_args()
    result = collect(json.loads(Path(args.sources).read_text()),Path(args.output))
    sys.exit(0 if result["status"]=="OK" else 2)
