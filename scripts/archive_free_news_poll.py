#!/usr/bin/env python3
"""Append immutable, content-addressed SHADOW news poll receipts. Stdlib only."""
import argparse
import collections
import datetime as dt
import hashlib
import json
import re
from pathlib import Path

HEX = re.compile(r"[0-9a-f]{64}")
SOURCE = re.compile(r"[a-z0-9_]{1,80}")
GIT_SHA = re.compile(r"[0-9a-f]{40}")
NUM = re.compile(r"[0-9]{1,24}")
VOLATILE = {"run_id", "first_seen_at_utc", "collected_at_utc", "payload_sha256"}

def sha(data):
    return hashlib.sha256(data).hexdigest()

def canonical(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()

def parse_utc(value):
    if not isinstance(value,str):
        raise ValueError("missing timestamp")
    parsed=dt.datetime.fromisoformat(value.replace("Z","+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset()!=dt.timedelta(0):
        raise ValueError("timestamp is not UTC")
    return parsed

def stamp(value):
    return value.isoformat(timespec="microseconds").replace("+00:00","Z")

def immutable_write(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        with path.open("xb") as f:
            f.write(data)
    except FileExistsError:
        if path.read_bytes()!=data:
            raise ValueError(f"immutable archive conflict: {path.name}")
        return False
    return True

def bounded_read(path, limit):
    with path.open("rb") as f:
        data=f.read(limit+1)
    if len(data)>limit:
        raise ValueError(f"input exceeds limit: {path.name}")
    return data

def archive(poll, root, collector_sha, run_id, attempt, trigger):
    if not (GIT_SHA.fullmatch(collector_sha) and NUM.fullmatch(run_id) and NUM.fullmatch(attempt)):
        raise ValueError("invalid trusted workflow identifiers")
    if trigger not in ("schedule","push","workflow_dispatch","offline_test"):
        raise ValueError("unexpected trigger")
    run_bytes=bounded_read(poll/"run.json",128_000)
    rows_bytes=bounded_read(poll/"items.jsonl",8_000_000)
    run=json.loads(run_bytes)
    rows=[json.loads(line) for line in rows_bytes.splitlines() if line.strip()]
    if run.get("research_only") is not True or run.get("schema_version")!="1.3":
        raise ValueError("unexpected run schema or mode")
    if str(run.get("github_run_id"))!=run_id or str(run.get("github_run_attempt"))!=attempt:
        raise ValueError("run identity does not match workflow")
    started=parse_utc(run["fetch_started_at_utc"])
    completed=parse_utc(run["fetch_completed_at_utc"])
    if started>completed or run.get("record_count")!=len(rows):
        raise ValueError("run counts or clock invalid")
    if run.get("status") not in ("OK","PARTIAL","UNAVAILABLE"):
        raise ValueError("unknown run status")
    receipts=run["sources"]
    groups=collections.defaultdict(list)
    by_source={}
    for receipt in receipts:
        source=receipt["source"]
        if not isinstance(source,str) or not SOURCE.fullmatch(source) or source in by_source:
            raise ValueError("invalid or duplicate source")
        requested=parse_utc(receipt["requested_at_utc"])
        observed=receipt["observed_at_utc"]
        if not started<=requested<=completed:
            raise ValueError("request outside run")
        if observed is not None and not requested<=parse_utc(observed)<=completed:
            raise ValueError("response outside run")
        by_source[source]=receipt
    for row in rows:
        source=row["source"]
        receipt=by_source.get(source)
        if receipt is None or row.get("research_only") is not True:
            raise ValueError("unknown source or non-research row")
        if row.get("run_id")!=run["run_id"] or row.get("observation_clock")!="RESPONSE_READ_COMPLETE":
            raise ValueError("row clock or identity mismatch")
        if not isinstance(row.get("dedupe_key"),str) or not HEX.fullmatch(row["dedupe_key"]):
            raise ValueError("invalid item key")
        if row.get("first_seen_at_utc")!=receipt["observed_at_utc"] or row.get("payload_sha256")!=receipt["payload_sha256"]:
            raise ValueError("row provenance mismatch")
        obs=parse_utc(row["first_seen_at_utc"])
        collected=parse_utc(row["collected_at_utc"])
        if not obs<=collected<=completed:
            raise ValueError("invalid collection time")
        if not isinstance(row["payload_sha256"],str) or not HEX.fullmatch(row["payload_sha256"]):
            raise ValueError("invalid payload digest")
        groups[source].append(row)
    for source,receipt in by_source.items():
        if receipt["items_retained"]!=len(groups[source]):
            raise ValueError("source count mismatch")
    # All checks before creating any files. Content-addressed snapshots omit only
    # per-observation fields, which are reconstructible from the receipt and offsets.
    snapshots={}
    pending=[]
    for source,receipt in by_source.items():
        source_rows=groups[source]
        if not source_rows:
            snapshots[source]={"count":0,"snapshot":None}
            continue
        stable=[{k:v for k,v in row.items() if k not in VOLATILE} for row in source_rows]
        order=sorted(range(len(stable)),key=lambda i:canonical(stable[i]))
        sorted_rows=[stable[i] for i in order]
        inverse=[0]*len(order)
        for sorted_i,input_i in enumerate(order):
            inverse[input_i]=sorted_i
        data=canonical({"schema_version":"1.0","source":source,"items":sorted_rows})
        digest=sha(data)
        relative=f"snapshots/{source}/{digest}.json"
        obs=parse_utc(receipt["observed_at_utc"])
        offsets=[(parse_utc(row["collected_at_utc"])-obs)//dt.timedelta(microseconds=1) for row in source_rows]
        snapshots[source]={"count":len(source_rows),"snapshot":relative,"snapshot_sha256":digest,
                           "input_order":inverse,"collected_offset_us":offsets}
        pending.append((root/relative,data))
    manifest={"schema_version":"1.0","mode":"SHADOW_RESEARCH_ONLY","collector_sha":collector_sha,
              "trigger":trigger,"run_json_sha256":sha(run_bytes),"items_jsonl_sha256":sha(rows_bytes),
              "run":run,"snapshots":snapshots}
    dest=root/"polls"/started.date().isoformat()/f"{run_id}-{attempt}.json"
    manifest_bytes=canonical(manifest)
    if dest.exists() and dest.read_bytes()!=manifest_bytes:
        raise ValueError("immutable poll conflict")
    new=sum(immutable_write(p,data) for p,data in pending)
    immutable_write(dest,manifest_bytes)
    if restore(dest,root)!=rows:
        raise ValueError("archive round-trip mismatch")
    return {"manifest":str(dest.relative_to(root)),"records":len(rows),"new_snapshots":new,
            "collection_status":run["status"],"coverage_status":run["coverage_status"]}

def restore(manifest_file,root):
    m=json.loads(manifest_file.read_bytes())
    rows=[]
    for receipt in m["run"]["sources"]:
        source=receipt["source"]
        pointer=m["snapshots"][source]
        if not pointer["count"]:
            continue
        # Derive location from validated source and digest, not a free-form path.
        digest=pointer["snapshot_sha256"]
        if not SOURCE.fullmatch(source) or not HEX.fullmatch(digest):
            raise ValueError("invalid snapshot pointer")
        data=(root/"snapshots"/source/f"{digest}.json").read_bytes()
        if sha(data)!=digest:
            raise ValueError("snapshot digest mismatch")
        snapshot=json.loads(data)
        if snapshot.get("source")!=source or len(snapshot["items"])!=pointer["count"]:
            raise ValueError("snapshot source or count mismatch")
        if sorted(pointer["input_order"])!=list(range(pointer["count"])) or len(pointer["collected_offset_us"])!=pointer["count"]:
            raise ValueError("invalid snapshot order")
        observed=parse_utc(receipt["observed_at_utc"])
        for i,offset in zip(pointer["input_order"],pointer["collected_offset_us"]):
            row=dict(snapshot["items"][i])
            row.update(run_id=m["run"]["run_id"],first_seen_at_utc=receipt["observed_at_utc"],
                       collected_at_utc=stamp(observed+dt.timedelta(microseconds=offset)),
                       payload_sha256=receipt["payload_sha256"])
            rows.append(row)
    if len(rows)!=m["run"]["record_count"]:
        raise ValueError("restored count mismatch")
    return rows

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--poll",type=Path,required=True)
    parser.add_argument("--archive-root",type=Path,required=True)
    parser.add_argument("--collector-sha",required=True)
    parser.add_argument("--run-id",required=True)
    parser.add_argument("--attempt",required=True)
    parser.add_argument("--trigger",required=True)
    args=parser.parse_args()
    print(json.dumps(archive(args.poll,args.archive_root,args.collector_sha,args.run_id,args.attempt,args.trigger)))
