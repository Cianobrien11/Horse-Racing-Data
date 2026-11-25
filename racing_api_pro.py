"""racing_api_pro.py - optional The Racing API (theracingapi.com) client. Only runs when RACING_API_USER and
RACING_API_PASS are set (Render > Environment, and GitHub > Settings > Secrets for the daily job).
Adds, per runner: RPR, Topspeed (TS), trainer 14-day form, jockey 14-day form, draw. Field names vary by plan,
so every lookup is defensive; anything missing is simply left out.
UNTESTED until credentials exist - run `python racing_api_pro.py --test YYYY-MM-DD` after signing up.
"""
import os, re, json, sys, base64, urllib.request

BASE = "https://api.theracingapi.com/v1"


def _auth():
    u, p = os.environ.get("RACING_API_USER"), os.environ.get("RACING_API_PASS")
    return ("Basic " + base64.b64encode(f"{u}:{p}".encode()).decode()) if u and p else None


def _get(path, **q):
    a = _auth()
    if not a: return None
    qs = "&".join(f"{k}={v}" for k, v in q.items())
    req = urllib.request.Request(f"{BASE}{path}?{qs}", headers={"Authorization": a})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode())


def nkey(s):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\([A-Z]{2,3}\)", "", s or "").lower())


def _num(v):
    try: return int(str(v).strip("-").split()[0])
    except Exception: return None


def racecards(date):
    """{(course_key, 'HH:MM'): {horse_key: {...}}} or {} when not configured / failed."""
    if not _auth(): return {}
    out = {}
    for path in ("/racecards/pro", "/racecards/standard"):
        try:
            d = _get(path, date=date, region_codes="gb&region_codes=ire")
        except Exception as e:
            print("[racing-api]", path, e); continue
        for rc in (d or {}).get("racecards", []):
            ck = nkey(rc.get("course")); t = (rc.get("off_time") or "")[:5]
            if t and len(t) == 4: t = "0" + t
            rr = {}
            for r in rc.get("runners", []):
                tr14 = r.get("trainer_14_days") or {}
                jk14 = r.get("jockey_14_days") or {}
                rr[nkey(r.get("horse"))] = dict(
                    rpr=_num(r.get("rpr")), ts=_num(r.get("ts")), ofr=_num(r.get("ofr")), draw=_num(r.get("draw")),
                    trainer=r.get("trainer"), jockey=r.get("jockey"),
                    trainer_14=dict(runs=_num(tr14.get("runs")), wins=_num(tr14.get("wins")), pct=tr14.get("percent")) if tr14 else None,
                    jockey_14=dict(runs=_num(jk14.get("runs")), wins=_num(jk14.get("wins")), pct=jk14.get("percent")) if jk14 else None,
                    headgear=r.get("headgear"), wind_surgery=r.get("wind_surgery"),
                    prev_rprs=[_num(x) for x in (r.get("rpr_history") or [])][:6])
            out[(ck, t)] = rr
        if out: break
    return out


def attach(runners, course, time, cards):
    rr = cards.get((nkey(course), time)) or {}
    n = 0
    for h in runners:
        x = rr.get(nkey(h["horse"]))
        if x: h["pro"] = x; n += 1
    return n


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--test":
        if not _auth(): print("RACING_API_USER / RACING_API_PASS not set"); sys.exit(1)
        c = racecards(sys.argv[2]); print(len(c), "races")
        for k, v in list(c.items())[:2]: print(k, json.dumps(list(v.values())[:2], indent=1))
