"""test_boxes.py - show today's / a given day's boxes with the new layout. Usage: python test_boxes.py [YYYY-MM-DD]"""
import json, os, sys
import handicap_assess as HA
d = sys.argv[1] if len(sys.argv) > 1 else "2026-12-09"
amap = json.load(open("course_abbrev_map.json", encoding="utf-8")) if os.path.exists("course_abbrev_map.json") else {}
races = json.load(open(f"predictions/handicap_{d}.json", encoding="utf-8"))
for r in races: HA.enrich_race(r, amap)
for box, items in HA.opportunities(races).items():
    print(f"\n{box} ({len(items)})")
    for it in items: print(f"  {it['horse']:24} {it['race']:22} {it.get('price') or '':6} {it['why'][:70]}")
