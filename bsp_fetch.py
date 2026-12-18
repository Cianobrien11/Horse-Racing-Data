"""bsp_fetch.py - Betfair Exchange SP (BSP) for UK & Irish horse racing, from Betfair's free daily files (18 Dec 2026).

Betfair publishes one CSV per day per country at promo.betfair.com/betfairsp/prices/
  dwbfprices{uk|ire}win{DDMMYYYY}.csv   (win market: BSP, morning WAP, pre-play min/max, traded volumes)
  dwbfprices{uk|ire}place{DDMMYYYY}.csv (place market BSP)
This script downloads them and writes a compact predictions/bsp_<date>.json keyed by off time + horse:
  {"1315": {"horsename": {"bsp": 6.4, "place_bsp": 2.1, "morning_wap": 7.2, "pp_max": 8.0, "pp_min": 5.9, "won": true}}}
Matched to our races by off time (UK clock) + normalised horse name.
Usage:  python bsp_fetch.py                 (yesterday + today)
        python bsp_fetch.py 2026-11-24 2026-12-17   (a date range - fills the history)
If Betfair blocks the download from a cloud server (GitHub Actions), run it on the laptop and push the bsp_*.json files.
"""
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PRED = os.path.join(HERE, "predictions")
URL = "https://promo.betfair.com/betfairsp/prices/dwbfprices{cty}{mkt}{ddmmyyyy}.csv"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"}


def nk(s):
    s = str(s or "").lower()
    s = re.sub(r"\((?:ire|gb|fr|ger|usa|us|uk|aus|nz|saf|ity|jpn|spa|pol|bra|arg|chi|can)\)", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


PAUSE = 4          # seconds between files - Betfair returns 429 (Too Many Requests) if asked faster


def _get(url, tries=4):
    """Download with a polite pause; on 429 wait longer and retry (30s, 60s, 120s)."""
    import urllib.error
    wait = 30
    for k in range(tries):
        time.sleep(PAUSE)
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            if e.code == 429 and k < tries - 1:
                print(f"    Betfair says too many requests - waiting {wait}s"); time.sleep(wait); wait *= 2; continue
            raise


def _f(x):
    try: return round(float(x), 2) if x not in (None, "", "0") else None
    except Exception: return None


def fetch_day(d):
    """Adds to any file already saved for the day; only downloads the country/market files still missing."""
    dd = dt.date.fromisoformat(d).strftime("%d%m%Y")
    fp_ = os.path.join(PRED, f"bsp_{d}.json")
    try: out = json.load(open(fp_, encoding="utf-8")) if os.path.exists(fp_) else {}
    except Exception: out = {}
    have = set(out.pop("_got", []) or [])
    got = []
    for cty in ("uk", "ire"):
        for mkt in ("win", "place"):
            if f"{cty}-{mkt}" in have: continue
            try:
                txt = _get(URL.format(cty=cty, mkt=mkt, ddmmyyyy=dd))
            except Exception as e:
                print(f"  {d} {cty} {mkt}: {str(e)[:80]}"); continue
            rows = list(csv.DictReader(io.StringIO(txt)))
            if not rows: continue
            got.append(f"{cty}-{mkt}:{len(rows)}"); have.add(f"{cty}-{mkt}")
            for r in rows:
                r = {k.strip().upper(): (v or "").strip() for k, v in r.items() if k}
                ev = r.get("EVENT_DT", "")                      # e.g. 18-12-2026 13:15
                m = re.search(r"(\d{1,2}):(\d{2})", ev)
                if not m: continue
                hhmm = f"{int(m.group(1))}{m.group(2)}"
                name = nk(r.get("SELECTION_NAME"))
                if not name: continue
                slot = out.setdefault(hhmm, {}).setdefault(name, {})
                if mkt == "win":
                    slot.update(bsp=_f(r.get("BSP")), morning_wap=_f(r.get("MORNINGWAP")), pp_max=_f(r.get("PPMAX")),
                                pp_min=_f(r.get("PPMIN")), pp_wap=_f(r.get("PPWAP")), won=r.get("WIN_LOSE") == "1",
                                menu=r.get("MENU_HINT"), cty=cty)
                else:
                    slot.update(place_bsp=_f(r.get("BSP")), placed=r.get("WIN_LOSE") == "1")
    if out: out["_got"] = sorted(have)
    return out, got, have


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    if len(a) >= 2: d0, d1 = dt.date.fromisoformat(a[0]), dt.date.fromisoformat(a[1])
    else:
        t = dt.date.today(); d0, d1 = t - dt.timedelta(days=1), t
    os.makedirs(PRED, exist_ok=True)
    d = d0; n = 0
    while d <= d1:
        ds = d.isoformat()
        out, got, have = fetch_day(ds)
        races = {k: v for k, v in out.items() if not k.startswith("_")}
        if out:
            json.dump(out, open(os.path.join(PRED, f"bsp_{ds}.json"), "w", encoding="utf-8"))
            n += 1
        miss = [x for x in ("uk-win", "uk-place", "ire-win", "ire-place") if x not in have]
        print(f"[bsp] {ds}: {sum(len(v) for v in races.values())} runners in {len(races)} races"
              + (f" | new: {', '.join(got)}" if got else " | nothing new")
              + (f" | still missing: {', '.join(miss)} (run again later)" if miss else " | complete"))
        d += dt.timedelta(days=1)
    print(f"Done - {n} day(s) saved")


if __name__ == "__main__":
    main()
