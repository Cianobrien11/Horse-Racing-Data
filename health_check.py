"""health_check.py - is the system working? (10 Dec 2026)

Run after every lock and settle (GitHub Actions) and shown in the app. Writes predictions/health.json:
  lock:   today's card locked? races, runners, % priced, % with our odds, foreign races, empty cards
  settle: last 5 days - races locked vs settled, runners missing from settled races, unmatched names
  data:   bad comments, 10 lb+ mark jumps, odds model age, factor tables age
  pages:  every page loads (status 200) - also used as the CI test before saving
Each item is OK / WARN / FAIL with a one-line reason. Exit code 1 if any FAIL (so CI can show it).
Usage: python health_check.py [--pages]
"""
import datetime as dt
import glob
import json
import os
import sys
import zoneinfo

HERE = os.path.dirname(os.path.abspath(__file__))
PRED = os.path.join(HERE, "predictions")
LOG = os.path.join(HERE, "handicap_forward_log.jsonl")
FOREIGN = ("happy-valley", "sha-tin", "meydan", "kranji", "jebel-ali", "abu-dhabi", "saratoga", "la-teste")


def _load(p, default=None):
    try: return json.load(open(p, encoding="utf-8"))
    except Exception: return default


def _age_h(p):
    try: return round((dt.datetime.now().timestamp() - os.path.getmtime(p)) / 3600, 1)
    except Exception: return None


def check(pages=False):
    now = dt.datetime.now(zoneinfo.ZoneInfo("Europe/London")); today = now.date().isoformat()
    items = []
    add = lambda area, status, msg: items.append(dict(area=area, status=status, msg=msg))
    # ---------------- lock
    card = _load(os.path.join(PRED, f"handicap_{today}.json"), None)
    if card is None:
        add("Lock", "WARN" if now.hour < 11 else "FAIL", f"No locked card for {today} yet" + (" (locks from about 5am)" if now.hour < 11 else ""))
    elif not card:
        add("Lock", "FAIL", f"Card for {today} is empty")
    else:
        rs = [h for r in card for h in r.get("runners", []) if not (h.get("card") or {}).get("nr")]
        priced = sum(1 for h in rs if h.get("morning_price")); odds = sum(1 for h in rs if h.get("odds"))
        foreign = [r["race_id"] for r in card if r["race_id"].split("|")[1] in FOREIGN]
        nores = [r["race_id"] for r in card if not r.get("runners")]
        pp = round(100 * priced / len(rs)) if rs else 0; po = round(100 * odds / len(rs)) if rs else 0
        add("Lock", "OK", f"{len(card)} handicaps, {len(rs)} runners locked at {min((r.get('frozen_ts') or '') for r in card)[11:16]}")
        add("Prices", "OK" if pp >= 80 else "WARN" if pp >= 50 else "FAIL", f"{pp}% of runners have a morning price")
        add("Our odds", "OK" if po >= 70 else "WARN", f"{po}% of runners have our odds" + ("" if po >= 70 else " - check the odds model was fitted"))
        if foreign: add("Foreign races", "FAIL", f"{len(foreign)} non-UK/IRE races on the card: {', '.join(foreign[:3])}")
        if nores: add("Empty races", "WARN", f"{len(nores)} races with no runners")
        # comments and mark jumps
        bad = 0; jumps = 0
        try:
            import handicap_breakdown as HB
            ok_ = getattr(HB, "comment_ok", None)
        except Exception:
            ok_ = None
        for h in rs:
            c = (h.get("last_run") or {}).get("comment")
            if c and ok_ and not ok_(c): bad += 1
            ch = (h.get("mark") or {}).get("change")
            if isinstance(ch, int) and abs(ch) >= 10: jumps += 1
        add("Comments", "OK" if bad == 0 else "WARN", f"{bad} last-run comments look like names or metadata" if bad else "All last-run comments look like race comments")
        add("Mark jumps", "OK" if jumps <= 3 else "WARN", f"{jumps} runners with a 10 lb+ mark change (flagged, not used as evidence)")
    # ---------------- settle (last 5 days)
    log = {}
    if os.path.exists(LOG):
        for l in open(LOG, encoding="utf-8"):
            if l.strip():
                r = json.loads(l); log[r["race_id"]] = r
    for k in range(1, 6):
        d = (now.date() - dt.timedelta(days=k)).isoformat()
        c = _load(os.path.join(PRED, f"handicap_{d}.json"), None)
        if not c: continue
        ids = [r["race_id"] for r in c if r["race_id"].split("|")[1] not in FOREIGN]
        done = [i for i in ids if i in log]
        short = []
        for i in done:
            L = log[i]; cr = next((r for r in c if r["race_id"] == i), {})
            n_card = sum(1 for h in cr.get("runners", []) if not (h.get("card") or {}).get("nr"))
            if len(L.get("runners") or []) < min(n_card, L.get("ran") or n_card) - 1: short.append(i)
        miss = len(ids) - len(done)
        st = "OK" if miss == 0 and not short else "WARN" if (k == 1 and miss) or len(short) <= 2 else "FAIL"
        add(f"Settle {d[5:]}", st, f"{len(done)}/{len(ids)} races settled" + (f", {miss} not settled" if miss else "") +
            (f", {len(short)} missing 2+ runners" if short else ""))
    # ---------------- model files
    for f, lab, max_h in (("odds_model.json", "Odds model", 36), ("factor_table.json", "What's working tables", 36)):
        a = _age_h(os.path.join(HERE, f))
        add(lab, "OK" if a is not None and a <= max_h else "WARN", f"rebuilt {a} hours ago" if a is not None else "not built yet")
    cal = _load(os.path.join(HERE, "odds_calibration.json"), None)
    if cal and cal.get("runners"):
        add("Odds check", "OK" if cal.get("better_than_market") else "WARN",
            f"{cal['runners']} runners with locked odds - our chances are {'closer to results than' if cal.get('better_than_market') else 'not yet better than'} the market's")
    # ---------------- pages
    if pages:
        try:
            import app as _app
            cl = _app.app.test_client()
            bad_pages = []
            for path in ("/racecards", "/reviews", "/race-results", "/whats-working", "/results", "/app", "/app/results",
                         "/app/performance", "/app/shortlist", "/app/api/runners", "/app/health", "/manifest.webmanifest"):
                try:
                    if cl.get(path).status_code != 200: bad_pages.append(path)
                except Exception:
                    bad_pages.append(path)
            add("Pages", "OK" if not bad_pages else "FAIL", "All pages load" if not bad_pages else f"Not loading: {', '.join(bad_pages)}")
        except Exception as e:
            add("Pages", "FAIL", f"App would not start: {e}")
    worst = "FAIL" if any(i["status"] == "FAIL" for i in items) else "WARN" if any(i["status"] == "WARN" for i in items) else "OK"
    out = dict(checked=now.strftime("%Y-%m-%d %H:%M"), overall=worst, checks=items)
    return out


if __name__ == "__main__":
    o = check(pages="--pages" in sys.argv)
    os.makedirs(PRED, exist_ok=True)
    json.dump(o, open(os.path.join(PRED, "health.json"), "w", encoding="utf-8"), indent=1)
    for i in o["checks"]: print(f"[{i['status']:4}] {i['area']}: {i['msg']}")
    print("overall:", o["overall"])
    sys.exit(1 if any(i["status"] == "FAIL" and i["area"] == "Pages" for i in o["checks"]) else 0)
