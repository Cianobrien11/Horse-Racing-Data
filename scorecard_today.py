"""scorecard_today.py - score UK/IRE hurdle racecards for a date (default: today).
Usage:  python scorecard_today.py                 (today)
        python scorecard_today.py 2026-10-28      (a given date)
Output: Scorecards_<date>.xlsx (UK sheet + Ireland sheet) and predictions/scorecard_<date>.json
Score = hurdle_scorecard.py score (ground-aware) + 10 pts lone-speed pace bonus.
Win %% uses b=0.25 (fitted on the earlier 60%% of the backtest). Prices are NOT read; compare fair odds yourself.
"""
import sys, os, re, json, datetime as dt, random
from collections import defaultdict
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import raceiq_hurdle_fields as H
import crawl_hurdles as CH
import hurdle_scorecard as SC
from crawl_hurdles_runner import make_playwright_fetcher

BASE = "https://www.racingtv.com"; LONE_BONUS = 10.0; B = 0.25
UK_LONG_PEN = 20.0   # UK only: -20 score pts if morning price is 10/1 or bigger
ODDS_RE = r"(\d{1,3}/\d{1,2}|Evs|Evens|EVS|EVENS)"

def frac_to_dec(tok):
    t = tok.strip().lower()
    if t.startswith("ev"): return 2.0
    a, b = t.split("/"); return round(int(a) / int(b) + 1, 3)

def nkey(s):
    s = re.sub(r"\((?:ire|gb|fr|ger|usa|uk|aus|nz|saf|ity|jpn)\)", "", str(s).lower())
    return re.sub(r"[^a-z0-9]", "", s)

def extract_prices(txt, names):
    """Morning prices from a racecard page. 1) 'Betting Forecast' line; 2) odds token on the
    lines just after the horse's name. Returns {nkey(name): decimal}."""
    want = {nkey(n): n for n in names}; out = {}
    fm = re.search(r"(?:Betting\s+)?Forecast[:\s]*\n?(.{0,1500})", txt, flags=re.I | re.S)
    if fm:
        for tok, nm in re.findall(ODDS_RE + r"\s+([A-Z][A-Za-z'\u2019 .\-]+?)(?=\s*(?:,|\d{1,3}/\d|Evs|Evens|\n|$))", fm.group(1)):
            k = nkey(nm)
            if k in want and k not in out: out[k] = frac_to_dec(tok)
    lines = txt.splitlines()
    for i, ln in enumerate(lines):
        k = nkey(ln)
        if k in want and k not in out:
            for nxt in lines[i + 1:i + 30]:
                if nkey(nxt) in want and nkey(nxt) != k: break
                m = re.fullmatch(r"\s*" + ODDS_RE + r"\s*", nxt)
                if m: out[k] = frac_to_dec(m.group(1)); break
    return out

def ckey(s): return re.sub(r"[^a-z]", "", str(s).lower())[:5]

def rp_going_map(page, date):
    """Going per course from Racing Post racecards (Racing TV cards don't show going).
    Reads the first race page per course and takes its 'Going:' line. {ckey(course): going}"""
    out = {}
    try:
        page.goto(f"https://www.racingpost.com/racecards/{date}", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)
        hrefs = page.evaluate("() => Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href')).join('\\n')") or ""
    except Exception as e:
        print("  !! Racing Post index failed:", e, flush=True); return out
    seen = set()
    for u in re.findall(r"(/racecards/\d+/[a-z0-9-]+/" + re.escape(date) + r"/\d+)", hrefs):
        k = ckey(u.split("/")[3])
        if k in seen: continue
        seen.add(k)
        try:
            page.goto("https://www.racingpost.com" + u, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2500)
            txt = page.evaluate("() => document.body.innerText") or ""
        except Exception:
            continue
        m = re.search(r"Going:\s*([^\n]+)", txt)
        if m: out[k] = m.group(1).strip()
    print(f"[going] Racing Post: {len(out)} courses {out}", flush=True)
    return out

PACE_JS = """() => {
  const labels = ['Rear','Held Up','Midfield','Prominent','Leader'];
  const hdr = {};
  for (const el of document.querySelectorAll('div,span,th,p,td')) {
    const t = (el.innerText || '').trim();
    if (labels.includes(t) && el.children.length === 0) { const r = el.getBoundingClientRect(); if (r.width > 0 && !(t in hdr)) hdr[t] = r.left + r.width / 2; }
  }
  if (Object.keys(hdr).length < 4) return {hdr: hdr, rows: []};
  const imgs = Array.from(document.querySelectorAll('img')).map(i => i.getBoundingClientRect()).filter(r => r.width > 10 && r.width < 80);
  const minX = Math.min(...Object.values(hdr)) - 120;
  const rows = [];
  for (const el of document.querySelectorAll('div,span,a,td,p')) {
    if (el.children.length) continue;
    const t = (el.innerText || '').trim();
    if (!t || t.length < 3 || labels.includes(t) || /^\\d+$/.test(t)) continue;
    const r = el.getBoundingClientRect(); if (!r.width) continue;
    const cy = r.top + r.height / 2;
    const cand = imgs.filter(b => Math.abs((b.top + b.height / 2) - cy) < 18 && b.left > r.right + 30 && b.left > minX);
    if (!cand.length) continue;
    const b = cand.reduce((p, q) => q.left > p.left ? q : p); const cx = b.left + b.width / 2;
    let best = null, bd = 1e9; for (const [k, x] of Object.entries(hdr)) { const d = Math.abs(x - cx); if (d < bd) { bd = d; best = k; } }
    rows.push({name: t, pos: best});
  }
  return {hdr: hdr, rows: rows};
}"""


def read_rtv_pace(page, names, date, cp):
    """Click Racing TV's PACE AND DRAW tab and read each runner's predicted position
    (Rear / Held Up / Midfield / Prominent / Leader). Returns {nkey(name): pos}. Never raises."""
    try:
        clicked = False
        for sel in ("text=PACE AND DRAW", "text=Pace and Draw", "text=Pace And Draw"):
            try:
                page.locator(sel).first.click(timeout=4000); clicked = True; break
            except Exception:
                pass
        if not clicked:
            return {}
        page.wait_for_timeout(2500)
        res = page.evaluate(PACE_JS) or {}
        out = {}
        want = {nkey(n): n for n in names}
        for row in res.get("rows", []):
            k = nkey(row["name"].replace("...", "").replace("\u2026", ""))
            if len(k) < 4: continue
            hit = [w for w in want if w == k or (len(k) >= 6 and w.startswith(k))]
            if len(hit) == 1 and hit[0] not in out:
                out[hit[0]] = row["pos"]
        if not out and not os.path.exists(os.path.join(HERE, f"pace_debug_{date}.json")):
            json.dump(dict(race=cp, result=res), open(os.path.join(HERE, f"pace_debug_{date}.json"), "w", encoding="utf-8"), indent=1)
        try:
            page.locator("text=RACECARD").first.click(timeout=2000)
        except Exception:
            pass
        return out
    except Exception as e:
        print("  (pace tab not read:", str(e)[:80], ")", flush=True)
        return {}


def tf_going_map(page=None):
    """Fallback going source: Timeform's racing home page lists today's meetings as
    'Course' then '| Going: ... |' in plain HTML. Only covers TODAY. {ckey(course): going}"""
    txt = ""
    try:
        import urllib.request
        req = urllib.request.Request("https://www.timeform.com/horse-racing",
                                     headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0 Safari/537.36"})
        raw = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
        txt = re.sub(r"<[^>]+>", "\n", raw)
    except Exception as e:
        print("  (Timeform direct fetch failed:", str(e)[:80], ")", flush=True)
    if "Going:" not in txt and page is not None:
        try:
            page.goto("https://www.timeform.com/horse-racing", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(3000)
            txt = page.evaluate("() => document.body.innerText") or ""
        except Exception as e:
            print("  (Timeform page failed:", str(e)[:80], ")", flush=True)
    out = {}
    lines = [l.strip() for l in txt.splitlines() if l.strip()]
    for i, ln in enumerate(lines):
        m = re.search(r"Going:\s*([^|]+)", ln)
        if not m:
            continue
        for j in range(i - 1, max(-1, i - 4), -1):
            name = re.sub(r"\s*\((IRE|GB)\)", "", lines[j]).strip(" |")
            if name and not name.startswith("Going") and re.search(r"[A-Za-z]", name) and len(name) < 40:
                k = ckey(name)
                if k and k not in out:
                    out[k] = m.group(1).strip().split(" (")[0]
                break
    print(f"[going] Timeform: {len(out)} courses {out}", flush=True)
    return out


_CBJ = os.path.join(HERE, "course_bias.json")
_CB = json.load(open(_CBJ, encoding="utf-8"))["courses"] if os.path.exists(_CBJ) else {}


def course_bias_led(course, going):
    """% of past winners that raced prominently early at this course (on this going if 12+ races)."""
    c = _CB.get(re.sub(r"[^a-z]", "", str(course or "").lower()))
    if not c: return None, 0
    g = str(going or "").lower()
    gk = "Heavy" if "heavy" in g else "Good to Soft" if ("good to soft" in g or "good to yielding" in g) \
        else "Soft" if ("soft" in g or "yield" in g) else "Good" if ("good" in g or "firm" in g) else None
    b = c.get(gk) if gk and c.get(gk) and c[gk]["races"] >= 12 else c.get("ALL")
    return (b["led"], b["races"]) if b else (None, 0)


_SHJ = os.path.join(HERE, "hurdle_data", "style_history.json")
_SH = json.load(open(_SHJ, encoding="utf-8"))["horses"] if os.path.exists(_SHJ) else {}


def holdup_rate(horse, date):
    """Shrunk share of the horse's last 5 sectional runs (before date) held up in the rear 40% early."""
    v = [q for d, q in _SH.get(nkey(horse), []) if d < date][-5:]
    return (sum(q >= 0.6 for q in v) + 2 * 0.40) / (len(v) + 2), len(v)


def or_change(x):
    """Today's OR (profile = race-day mark for today's race) minus OR at the horse's last run with an OR."""
    od = x.get("or_today")
    if not isinstance(od, int): return None
    for f in x.get("form_rows") or []:          # form rows are most-recent first
        if isinstance(f.get("or"), int): return od - f["or"]
    return None


def furlongs(d):
    f = 0.0
    for p, m in ((r"(\d+)m", 8), (r"(\d+)f", 1), (r"(\d+)y", 1 / 220)):
        mm = re.search(p, str(d or ""))
        if mm: f += float(mm.group(1)) * m
    return f or None

def slug_name(pp):
    s = pp.rstrip("/").split("/")[-1]
    s = re.sub(r"-(united-kingdom|united-states|ireland|france|germany|usa|great-britain|australia|new-zealand|south-africa|"
               r"japan|italy|argentina|brazil|chile|canada|spain|uae|qatar|saudi-arabia|hong-kong|belgium|czech-republic)$", "", s)
    parts = s.split("-")
    if len(parts) >= 3 and len(parts[-1]) == 1: parts = parts[:-1]      # duplicate-name suffix, e.g. electric-avenue-b
    return " ".join(w.capitalize() for w in parts)

def load_history():
    """Race IQ history per horse. Uses the full local dataset when present (laptop),
    otherwise the compact hurdle_data/raceiq_history.json (GitHub / website)."""
    full = os.path.join(HERE, "hurdle_data", "_consolidated_full_clean.json")
    if os.path.exists(full):
        c = json.load(open(full, encoding="utf-8"))
        return SC.build_hist(c["runners"])
    h = json.load(open(os.path.join(HERE, "hurdle_data", "raceiq_history.json"), encoding="utf-8"))["horses"]
    return {k: [(d, iq) for d, iq in v] for k, v in h.items()}

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    preview = "--preview" in sys.argv
    date = args[0] if args else dt.date.today().isoformat()
    hist = load_history()
    import zoneinfo
    now_uk = dt.datetime.now(zoneinfo.ZoneInfo("Europe/London"))
    from playwright.sync_api import sync_playwright
    rows, skipped = [], 0
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True); page = br.new_context(locale="en-GB").new_page()
        fetch = make_playwright_fetcher(page)
        # racecard index renders its race links late (SPA) - wait for them explicitly
        idx = ""; links = []
        for url in (f"{BASE}/racecards/{date}", f"{BASE}/racecards"):
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass
            try:
                page.wait_for_selector(f"a[href*='/racecards/{date}/']", timeout=20000)
            except Exception:
                pass
            page.wait_for_timeout(1500)
            try:
                hrefs = page.evaluate("() => Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href')).join('\\n')") or ""
                txt = page.evaluate("() => document.body.innerText") or ""
            except Exception:
                hrefs, txt = "", ""
            idx = txt + "\n" + hrefs
            links = sorted(set(re.findall(r"/racecards/" + re.escape(date) + r"/[a-z0-9-]+/\d{3,4}", idx)))
            if links:
                break
        if not links:
            dbg = os.path.join(HERE, f"racecard_debug_{date}.txt")
            open(dbg, "w", encoding="utf-8").write("URL: " + page.url + "\n\n" + idx)
            print(f"[debug] no race links found - page dump saved to {dbg}", flush=True)
            br.close(); return
        links = [l for l in links if not any(h in l.split("/")[3] for h in CH.FOREIGN_HINTS)]
        print(f"[cards] {date}: {len(links)} UK/IRE race links", flush=True)
        rp_going = {}   # Racing Post going lookup removed 23 Nov 2026 (site blocks automated access)
        if date == now_uk.date().isoformat():
            for k, v in tf_going_map(page).items():
                rp_going.setdefault(k, v)
        if not rp_going:
            print("  !! no going from Racing Post or Timeform - ground parts of the score will be skipped", flush=True)
        prof = {}
        for cp in links:
            try:
                page.goto(BASE + cp, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_selector("a[href*='/profiles/horse/']", timeout=20000)
            except Exception:
                pass
            page.wait_for_timeout(1000)
            txt = (page.evaluate("() => document.body.innerText") or "") + "\n" + (page.evaluate(
                "() => Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href')).join('\\n')") or "")
            cls = H.classify_race_type(H.result_header(txt) or txt)
            if cls["discipline"] != "hurdle":
                continue
            hhmm = cp.split("/")[-1]
            if date == now_uk.date().isoformat() and len(hhmm) in (3, 4):
                off = now_uk.replace(hour=int(hhmm[:-2]), minute=int(hhmm[-2:]), second=0, microsecond=0)
                if off <= now_uk + dt.timedelta(minutes=5):
                    print(f"  .. skipped {cp} - already off or about to start (not a fair pre-race pick)", flush=True)
                    continue
            if not os.path.exists(os.path.join(HERE, f"racecard_sample_{date}.txt")):
                open(os.path.join(HERE, f"racecard_sample_{date}.txt"), "w", encoding="utf-8").write(cp + "\n\n" + txt)
            meta = H.parse_race_meta(txt, path=cp)
            if not meta.get("going"):
                # racecard pages show going as a labelled field ("Going: Good To Soft") or a
                # standalone line, not in the result-header conditions line
                gw = r"(?:Good|Firm|Soft|Heavy|Yielding)"
                gm = re.search(r"Going\s*[:\-]?\s*\n?\s*(" + gw + r"(?:\s+[Tt]o\s+" + gw + r")?)", txt) or \
                     re.search(r"(?m)^\s*(" + gw + r"(?:\s+[Tt]o\s+" + gw + r")?)\s*(?:\(|$)", txt)
                if gm:
                    meta["going"] = gm.group(1).strip().title()
                elif rp_going.get(ckey(cp.split("/")[3])):
                    meta["going"] = rp_going[ckey(cp.split("/")[3])]
                else:
                    open(os.path.join(HERE, f"racecard_going_debug_{date}.txt"), "w", encoding="utf-8").write(cp + "\n\n" + txt[:6000])
                    print("  !! going not found on", cp, "(debug saved)", flush=True)
            pps = list(dict.fromkeys(re.findall(r"/profiles/horse/[a-z0-9-]+", txt)))
            if len(pps) < 2:
                print("  !! no runners parsed", cp); skipped += 1; continue
            runners = []
            for pp in pps:
                if pp not in prof: prof[pp] = fetch(BASE + pp)
                ptxt = prof[pp]
                runners.append({"horse": slug_name(pp), "profile_path": pp, "form_rows": H.parse_form_rows(ptxt),
                                "or_today": H.parse_profile_header(ptxt).get("or_today")})
            country = H.country_from_profile(prof[pps[0]])
            race = {"race_id": f"{date}|{cp.split('/')[-2]}|{cp.split('/')[-1]}", "date": date, "country": country,
                    "bucket": cls["bucket"], "grade": cls.get("grade"), **meta}
            s, fs = SC.score_field(race, runners, hist)
            e = [SC.prior_iq(hist, x["horse"], date, "entryspd_mph") for x in runners]
            have = sorted([(v, i) for i, v in enumerate(e) if v is not None], reverse=True)
            lone = have[0][1] if len(have) >= max(4, 0.6 * len(runners)) and have[0][0] - have[1][0] >= 0.5 else None
            if lone is not None: s[lone] += LONE_BONUS
            p = SC.probs(s, B)
            prices = extract_prices(txt, [x["horse"] for x in runners])
            try:
                import racecard_extras as _RCX
                _card = _RCX.parse_card_runners(txt)
            except Exception:
                _card = {}
            rtv_pace = read_rtv_pace(page, [x["horse"] for x in runners], date, cp)
            mp = [prices.get(nkey(x["horse"])) for x in runners]
            got = [v for v in mp if v]
            book = sum(1 / v for v in got) if got else 0
            if len(got) < 0.6 * len(runners) or len(set(got)) <= 1 or book > 1.45:
                if got: print(f"  !! discarded unreliable prices on {cp} ({len(got)} found, book {100*book:.0f}%)", flush=True)
                mp = [None] * len(runners)
            if not any(mp):
                print(f"  !! no morning prices found on {cp} (see racecard_sample_{date}.txt)", flush=True)
            # price-adjusted score: UK only, -20 if 10/1+ (decimal >= 11)
            adj = [s[i] - (UK_LONG_PEN if (country == "ENG" and mp[i] and mp[i] >= 11) else 0) for i in range(len(runners))]
            fav_p = min([v for v in mp if v], default=None)
            top_i = max(range(len(runners)), key=lambda i: s[i])
            fu = furlongs(meta.get("distance"))
            agree = bool(fav_p and mp[top_i] == fav_p and mp[top_i] <= 2.5)
            narrowed = agree and not (country == "ENG" and cls["bucket"] == "handicap") and len(runners) >= 7 and (fu or 0) < 24
            bias_led, bias_n = course_bias_led(meta.get("course"), meta.get("going"))
            hr = [holdup_rate(x["horse"], date) for x in runners]
            orc = [or_change(x) for x in runners]
            order = sorted(range(len(runners)), key=lambda i: -s[i])
            for rk, i in enumerate(order, 1):
                f = fs[i]; flags = []
                if i == lone: flags.append("lone speed")
                if f["_soft_switch"]: flags.append("much softer ground")
                if f["_proven"] and f.get("ground", 0) >= 0.5: flags.append("proven on going")
                if not f.get("form"): flags.append("no jumps form")
                if cls["bucket"] == "handicap" and orc[i] is not None and orc[i] <= -5: flags.append(f"WARNING: dropped {-orc[i]} lbs")
                if cls["bucket"] == "handicap" and orc[i] is not None and -5 < orc[i] < 0: flags.append(f"dropped {-orc[i]} lbs")
                if fav_p and mp[i] == fav_p and i != top_i: flags.append("WARNING: favourite not top-scored")
                if i == top_i and agree: flags.append("AGREE: top pick = fav 6/4 or shorter" + (" (rule bet)" if narrowed else " (outside rule)"))
                rows.append(dict(race_id=race["race_id"], frozen_ts=dt.datetime.now().isoformat(timespec="seconds"),
                                 country=country, course=meta.get("course"), time=meta.get("off_time"), type=cls["bucket"],
                                 grade=cls.get("grade"), going=meta.get("going"), distance=meta.get("distance"),
                                 runners=len(runners), rank=rk, horse=runners[i]["horse"], score=round(s[i], 1),
                                 win_pct=round(100 * p[i], 1), fair_odds=round(1 / p[i], 2), flags=", ".join(flags),
                                 rtv_pace=rtv_pace.get(nkey(runners[i]["horse"])),
                                 card={k: v for k, v in (_card.get(_RCX.nkey(runners[i]["horse"])) or {}).items() if k != "name"} if _card else None,
                                 morning_price=mp[i], market_pct=round(100 / mp[i], 1) if mp[i] else None,
                                 adj_score=round(adj[i], 1), is_top=i == top_i, is_fav=bool(fav_p and mp[i] == fav_p),
                                 rule_skip4=bool(i == top_i and mp[i] and mp[i] <= 5.0),
                                 rule_ire_skip3=bool(i == top_i and country == "IRE" and mp[i] and mp[i] <= 4.0),
                                 rule_fav_narrowed=bool(i == top_i and narrowed),
                                 course_led_pct=bias_led, course_bias_races=bias_n,
                                 holdup_rate=round(hr[i][0], 2), holdup_runs=hr[i][1],
                                 or_change=orc[i],
                                 rule_drop_1to4=bool(cls["bucket"] == "handicap" and orc[i] is not None and -5 < orc[i] < 0),
                                 rule_drop_5plus=bool(cls["bucket"] == "handicap" and orc[i] is not None and orc[i] <= -5),
                                 rule_holdup_fair=bool(hr[i][1] >= 2 and hr[i][0] >= 0.5 and bias_led is not None and bias_led <= 42),
                                 rule_holdup_3m=bool(hr[i][1] >= 2 and hr[i][0] >= 0.5 and (fu or 0) >= 24),
                                 rule_bias_prominent=bool(i == top_i and bias_led is not None and bias_led >= 55
                                                          and rtv_pace.get(nkey(runners[i]["horse"])) in ("Leader", "Prominent"))))
            print(f"  ok {meta.get('course')} {meta.get('off_time')} {cls['bucket']} ({len(runners)} runners, {country}, "
                  f"going {meta.get('going')}, prices {sum(1 for v in mp if v)}/{len(runners)}, pace {len(rtv_pace)}/{len(runners)})", flush=True)
        br.close()
    os.makedirs(os.path.join(HERE, "predictions"), exist_ok=True)
    stamp = dt.datetime.now().strftime("%H%M")
    json.dump([{k: r[k] for k in ("race_id", "horse", "morning_price", "time")} for r in rows],
              open(os.path.join(HERE, "predictions", f"prices_{date}_{stamp}.json"), "w", encoding="utf-8"), indent=1)
    pj = os.path.join(HERE, "predictions", f"scorecard_{date}.json")
    if preview:
        pv = os.path.join(HERE, "predictions", f"preview_{date}.json")
        json.dump([dict(r, preview=True) for r in rows], open(pv, "w", encoding="utf-8"), indent=1)
        print(f"[preview] {date}: {len(rows)} runners -> {pv} (NOT locked; morning run locks the real picks)")
    elif os.path.exists(pj):
        print(f"[freeze] {pj} already exists - frozen picks are NOT overwritten (Excel still rebuilt)")
    else:
        json.dump(rows, open(pj, "w", encoding="utf-8"), indent=1)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook(); wb.remove(wb.active)
    cols = ["course", "time", "type", "grade", "going", "distance", "runners", "rank", "horse", "score", "win_pct", "fair_odds", "flags"]
    for cty, name in (("ENG", "UK"), ("IRE", "Ireland")):
        pen_hdr = "price-adjusted score (-20 if 10/1+)" if cty == "ENG" else "price-adjusted score (no penalty in Ireland)"
        ws = wb.create_sheet(name); ws.append(cols + ["price (decimal; morning price auto-filled, overwrite if needed)",
                                                      "market % (raw)", pen_hdr])
        n = 1
        for r in sorted([r for r in rows if r["country"] == cty], key=lambda r: (r["time"] or "", r["rank"])):
            adj = f'=IF(N{n+1}="",J{n+1},IF(N{n+1}>=11,J{n+1}-20,J{n+1}))' if cty == "ENG" else f'=J{n+1}'
            n += 1; ws.append([r[k] for k in cols] + [r.get("morning_price"),
                                                      f'=IF(N{n}="","",ROUND(100/N{n},1))', adj])
        for cc in ws[1]: cc.font = Font(bold=True, color="FFFFFF"); cc.fill = PatternFill("solid", fgColor="1F4E78")
        ws.freeze_panes = "A2"
    out = os.path.join(HERE, f"Scorecards_{date}.xlsx"); wb.save(out)
    print(f"[done] {len(rows)} runners scored, {skipped} races skipped -> {out}")

if __name__ == "__main__":
    main()
