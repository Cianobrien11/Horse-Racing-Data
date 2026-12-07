"""backfill_flat_settle.py - one-off: settle the flat handicaps missed since 24 Nov
(draw '(8)' was read as the horse name) and drop non-UK/IRE races from the log.
Usage: python backfill_flat_settle.py"""
import datetime as dt, glob, json, os
import handicap_breakdown as HB

NOT_UKIRE = ("happy-valley", "sha-tin", "meydan", "kranji")
LOG = HB.LOG

def clean_log():
    if not os.path.exists(LOG): return
    rows = [l for l in open(LOG, encoding="utf-8") if l.strip()]
    keep = [l for l in rows if json.loads(l)["race_id"].split("|")[1] not in NOT_UKIRE]
    open(LOG, "w", encoding="utf-8").writelines(keep)
    print(f"[clean] removed {len(rows) - len(keep)} non-UK/IRE rows")

def clean_cards():
    for f in glob.glob(os.path.join(HB.PRED, "handicap_2*.json")):
        races = json.load(open(f, encoding="utf-8"))
        keep = [r for r in races if r["race_id"].split("|")[1] not in NOT_UKIRE]
        if len(keep) != len(races):
            json.dump(keep, open(f, "w", encoding="utf-8"), ensure_ascii=False)
            print(f"[clean] {os.path.basename(f)}: dropped {len(races) - len(keep)} foreign races")

clean_log(); clean_cards()
today = dt.date.today().isoformat()
for f in sorted(glob.glob(os.path.join(HB.PRED, "handicap_2*.json"))):
    d = os.path.basename(f)[9:19]
    if d < "2026-11-24" or d >= today: continue
    print(f"\n=== {d} ===", flush=True)
    try:
        HB.settle(d)
    except Exception as e:
        print("  settle failed:", e)
clean_log()
print("\nDone - tell Quick")
