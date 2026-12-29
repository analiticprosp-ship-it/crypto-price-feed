"""Research-only merge. Legacy pre-request timestamps are not PIT-safe."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

def time_key(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("receipt timestamp missing timezone")
    return t

def merge(paths):
    ledger, seen = {}, set()
    duplicates = 0
    for path in paths:
        for line in Path(path).read_text().splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            identity = hashlib.sha256(json.dumps(row,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
            if identity in seen:
                duplicates += 1
                continue
            seen.add(identity)
            key, observed = row["dedupe_key"], row["first_seen_at_utc"]
            time_key(observed)
            entry = ledger.setdefault(key, {"dedupe_key":key,"source":row["source"],
                        "first_seen_at_utc":observed,"first_response_seen_at_utc":None,"observations":[]})
            if time_key(observed) < time_key(entry["first_seen_at_utc"]):
                entry["first_seen_at_utc"] = observed
            if row.get("observation_clock") == "RESPONSE_READ_COMPLETE":
                previous = entry["first_response_seen_at_utc"]
                if previous is None or time_key(observed) < time_key(previous):
                    entry["first_response_seen_at_utc"] = observed
            entry["observations"].append(row)
    for entry in ledger.values():
        entry["observations"].sort(key=lambda r: time_key(r["first_seen_at_utc"]))
    return {"observations":len(seen),"unique_source_items":len(ledger),
            "repeat_observations":len(seen)-len(ledger),"duplicate_receipt_rows":duplicates,
            "items_with_response_time":sum(v["first_response_seen_at_utc"] is not None for v in ledger.values()),
            "items":sorted(ledger.values(),key=lambda r:r["dedupe_key"])}

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("inputs",nargs="+")
    p.add_argument("--output",required=True)
    a = p.parse_args()
    result = merge(a.inputs)
    out = Path(a.output)
    if out.exists():
        raise FileExistsError(out)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k != "items"}))
