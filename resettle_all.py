"""resettle_all.py - redo the RESULTS for every settled date with the fixed result reader and name matching.
Locked morning cards (predictions/handicap_<date>.json) are NOT touched: only the results log is rebuilt.
Old log backed up to handicap_forward_log_bak_1208.jsonl. Usage: python resettle_all.py"""
import json, os, shutil
import handicap_breakdown as HB
shutil.copy(HB.LOG, "handicap_forward_log_bak_1208.jsonl")
dates = sorted({json.loads(l)["date"] for l in open(HB.LOG, encoding="utf-8") if l.strip()})
before = len({json.loads(l)["race_id"] for l in open(HB.LOG, encoding="utf-8") if l.strip()})
for d in dates:
    print("\n===", d, "===", flush=True)
    try: HB.resettle(d)
    except Exception as e: print("  failed:", e)
rows = {}
for l in open(HB.LOG, encoding="utf-8"):
    if l.strip(): r = json.loads(l); rows[r["race_id"]] = r
short = sum(1 for r in rows.values() if len(r["runners"]) < r["ran"])
print(f"\nraces before {before}, after {len(rows)}; races still missing runners: {short}")
print("Done - tell Quick")
