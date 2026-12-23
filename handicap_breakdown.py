"""handicap_breakdown.py - race-by-race HANDICAP breakdown (flat, hurdle, chase; all distances).

For every UK/IRE handicap on the day, each runner gets a full pre-race breakdown:
  form (last 6 runs, same code), form on today's going, at this track, at this trip,
  handicap mark (today's OR vs last winning mark, highest winning mark, best mark placed off,
  change since last run, ran to a higher mark), last-run in-running comment, whether the
  last-run form has been FRANKED since (how the horses around it have run), days off,
  class move, code switch - plus a transparent 0-100 Handicap Breakdown score.
Score v1 is PRE-DECLARED and frozen (weights below). It is a forward test only - it has not
been backtested, and the hurdle backtest found mark features alone add little over the market.

Usage:
  python handicap_breakdown.py --freeze [YYYY-MM-DD]   lock today's (or a date's) breakdowns, pre-race
  python handicap_breakdown.py --settle YYYY-MM-DD     settle a frozen day after racing
  python handicap_breakdown.py --settle-recent         settle any unsettled frozen day in the last 4 days
  python handicap_breakdown.py --report                forward record
  python handicap_breakdown.py --learn                 rebuild the lessons table (what is working)
Output: predictions/handicap_<date>.json (immutable), handicap_forward_log.jsonl
"""
import os, re, sys, json, time, datetime as dt
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import handicap_review as HR
LESSONS = os.path.join(HERE, "handicap_lessons.json")
BASE = "https://www.racingtv.com"
PRED = os.path.join(HERE, "predictions"); LOG = os.path.join(HERE, "handicap_forward_log.jsonl")
SCORE_VERSION = "hcap-index-v1-2026-11-23 (internal index, not shown)"
WEIGHTS = {"form": 25, "mark": 20, "going": 12, "trip": 12, "franked": 10, "course": 8, "comment": 8, "fresh": 5}
MO = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
POS_CUES = ["not clear run", "no clear run", "hampered", "short of room", "denied a clear", "stayed on", "kept on",
            "finished well", "nearest finish", "unlucky", "slowly away", "missed break", "badly hampered", "checked",
            "squeezed", "awkward start", "too much to do", "ran on", "headway final", "closing"]
NEG_CUES = ["weakened", "never dangerous", "no extra", "pulled up", "lost action", "bled", "never involved",
            "tailed off", "always behind", "beaten when", "dropped away", "faded", "no impression",
            "lost place", "made mistake", "blundered", "unseated", "fell", "jumped badly", "reluctant", "refused"]


# ------------------------------------------------------------------ helpers
def iso(s):
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})", s or "")
    return dt.date(int(m.group(3)), MO[m.group(2).title()], int(m.group(1))).isoformat() if m else None


_CTRY = r"(?:ire|gb|fr|ger|usa|us|uk|aus|nz|saf|ity|jpn|spa|pol|bra|arg|chi|can|hk|swe|den|nor|cze|hun|bel|ned|swi|aut|tur|jpn|qat|uae|kor)"
def nk(s):
    t = str(s or "").lower().strip()
    t = re.sub(r"\(\s*" + _CTRY + r"\s*\)", "", t)          # 'Lirion (FR)'
    t = re.sub(r"[\s-]+" + _CTRY + r"$", "", t)                # 'Bucephalus Ger' / slug suffix
    t = re.sub(r"[\s-]+(?:united-states|united states|great-britain|ireland|france)$", "", t)
    t = re.sub(r"\s+[a-z]$", "", t)                         # duplicate-name letter, 'Manuelito B'
    return re.sub(r"[^a-z0-9]", "", t)


_RACING_WORDS = re.compile(r"\b(led|held|tracked|prominent|ridden|pushed|headway|weakened|kept|stayed|outpaced|chased|rear|mid|"
                           r"behind|close|furlong|out|lead|pace|start|hampered|slowly|no extra|one pace|always|soon|jumped|blundered|"
                           r"mistake|fell|pulled|unseated|towards|in touch|reminders|driven|went|never|disputed|smooth|travelled|clear|made all|brought down|midfield|unchallenged|comfortably|won|eased|refused|ran out)\b", re.I)


def comment_ok(c):
    """Reject strings that are not in-running comments (owner/trainer/jockey names, syndicates, empty, too short)."""
    c = (c or "").strip()
    if len(c) < 15 or c.count(" ") < 2: return False
    if c.lower().startswith(("winning time", "miss ", "mr ", "mrs ")): return False
    if not _RACING_WORDS.search(c): return False
    if re.fullmatch(r"[A-Z][\w'.\- ]{0,30}\s(?:&|and)\s[A-Z][\w'.\- ]{0,30}", c): return False
    return True


def furl(d):
    f = 0.0
    for p, m in ((r"(\d+)m", 8), (r"(\d+)f", 1), (r"(\d+)y", 1 / 220)):
        mm = re.search(p, str(d or ""))
        if mm: f += float(mm.group(1)) * m
    return round(f, 2) or None


def ggrp(g):
    g = (g or "").lower()
    if not g: return None
    if "std" in g or "standard" in g or "slow" in g or "fast" in g and "firm" not in g: return "AW"
    if "heavy" in g or g in ("hvy", "hy"): return "Heavy"
    if ("good" in g or "gd" in g) and ("soft" in g or "sft" in g or "yield" in g): return "GtS"
    if "soft" in g or "sft" in g or "yield" in g or g in ("ys", "y"): return "Soft"
    if "firm" in g or "fm" in g: return "GtF"
    if "good" in g or g in ("gd", "g"): return "Good"
    return None


GNAME = {"AW": "all-weather", "Heavy": "heavy", "Soft": "soft", "GtS": "good to soft", "Good": "good", "GtF": "good to firm/firm"}


def code_of(header):
    h = (header or "").lower()
    if "hurdle" in h: return "hurdle"
    if "chase" in h or "steeplechase" in h: return "chase"
    if "national hunt flat" in h or "bumper" in h: return "nhflat"
    return "flat"


def row_code(t): return {"H": "hurdle", "C": "chase", "F": "flat", "B": "nhflat"}.get(t)


def course_match(abbr, slug, amap):
    if not abbr or not slug: return False
    if abbr in amap: return amap[abbr] == slug
    a = abbr.lower(); s = slug.replace("-", "")
    if not s.startswith(a[0]): return False
    i = 0
    for ch in s:
        if i < len(a) and ch == a[i]: i += 1
    return i == len(a)


def run_score(r):
    """0-1: 1 = won, falls/PU near 0, otherwise by finishing position in field."""
    if not r.get("completed"):
        return 0.0 if r.get("pos_token") in ("F", "UR", "BD", "RO", "REF", "SU") else 0.1
    fp, fl = r.get("finish_pos"), r.get("field")
    if not fp or not fl or fl < 2: return 0.5
    return 0.15 + 0.85 * (fl - fp) / (fl - 1)


# ------------------------------------------------------------------ profile form (with beaten + result link)
def parse_form(text):
    """Racing TV profile FORM table -> rows most-recent first, incl. beaten distance and result link."""
    i = text.upper().find("\nFORM\n"); block = text[i:] if i >= 0 else text
    hrefs = re.findall(r"/results/(\d{4}-\d{2}-\d{2})/([a-z0-9-]+)/(\d{3,4})", text)
    by_date = {}
    for d, c, t in hrefs: by_date.setdefault(d, f"/results/{d}/{c}/{t}")
    dl = [(m.start(), m.group(1)) for m in re.finditer(r"\n(\d{1,2}\s+[A-Z][a-z]{2}\s+\d{4})\n", block)]
    rows = []
    for k, (off, dstr) in enumerate(dl):
        end = dl[k + 1][0] if k + 1 < len(dl) else len(block)
        cells = [c.strip() for c in block[off:end].split("\n") if c.strip()]
        ti = next((ci for ci, c in enumerate(cells) if re.fullmatch(r"[HCBF]", c)), None)
        if ti is None or ti + 1 >= len(cells): continue
        pm = re.match(r"(F|PU|UR|BD|RO|REF|SU|CO|\d{1,2})(?:/(\d{1,2}))?$", cells[ti + 1])
        if not pm: continue
        tok = pm.group(1).upper(); d = iso(dstr)
        after = cells[ti + 2:]
        beaten = None
        if after and re.fullmatch(r"[\d\u00bc\u00bd\u00be\.]+|nse|hd|shd|nk|sh|dht|dist|-", after[0], re.I):
            beaten = after[0]
        orv = next((int(c) for c in reversed(after) if re.fullmatch(r"\d{2,3}", c)), None)
        spt = next((c for c in after if re.fullmatch(r"\d{1,3}/\d{1,3}[FfJjCc]?|Evs?[Ff]?|Evens[Ff]?", c)), None)
        sp_dec = None
        if spt:
            m_ = re.match(r"(\d+)/(\d+)", spt)
            sp_dec = round(int(m_.group(1)) / int(m_.group(2)) + 1, 2) if m_ else 2.0
        jk = next((c for c in after if re.search(r"[A-Za-z]{2}", c) and " " in c and not re.search(r"replay|watch", c, re.I)), None)
        rows.append(dict(date=d, course=cells[1] if ti >= 2 else None, dist=cells[2] if ti >= 3 else None,
                         going=cells[3] if ti >= 4 else None, cl=cells[4] if ti >= 5 else None,
                         type=cells[ti], code=row_code(cells[ti]), pos_token=tok,
                         finish_pos=int(tok) if tok.isdigit() else None, field=int(pm.group(2)) if pm.group(2) else None,
                         completed=tok.isdigit(), beaten=beaten, or_=orv, result_path=by_date.get(d), sp_dec=sp_dec,
                         fav=bool(spt and spt[-1:] in "FfJjCc" and "/" in spt or (spt or "").lower().endswith("f")), jockey=jk))
    return rows


def last_run_comment(result_text, horse):
    """In-running comment for `horse` on a Racing TV result page (line after SP in its block)."""
    lines = [l.strip() for l in (result_text or "").split("\n") if l.strip()]
    key = nk(horse)
    for i, l in enumerate(lines):
        if nk(l) == key or (len(key) > 6 and nk(l).startswith(key)):
            for l2 in lines[i + 1:i + 18]:
                if l2.startswith(("J:", "T:")) or len(l2) < 22 or l2.count(" ") < 3: continue
                if re.match(r"^\d+(st|nd|rd|th)$", l2): break
                if not comment_ok(l2): continue
                return l2
    return None


def result_connections(result_text, horse):
    """Jockey and trainer for `horse` on a Racing TV result page (J: / T: lines in its block)."""
    lines = [l.strip() for l in (result_text or "").split("\n") if l.strip()]
    key = nk(horse); out = {}
    for i, l in enumerate(lines):
        if nk(l) == key or (len(key) > 6 and nk(l).startswith(key)):
            for k_ in range(i + 1, min(i + 14, len(lines))):
                l2 = lines[k_]
                if re.match(r"^\d+(st|nd|rd|th)$", l2): break
                for tag, nm in (("J:", "jockey"), ("T:", "trainer")):
                    if l2.startswith(tag) and nm not in out:
                        v = l2[2:].strip() or (lines[k_ + 1] if k_ + 1 < len(lines) else "")
                        if nm == "jockey":
                            cm_ = re.search(r"(\d{1,2})\s*\(?lb\)", v); out["claim"] = int(cm_.group(1)) if cm_ else 0
                        out[nm] = re.sub(r"\s*\(?\d{1,2}\s*\(?lb\)", "", v).strip()
            if out: return out
    return out


CONN_LOG = os.path.join(HERE, "connections_log.jsonl")


def log_connections(race_id, date, code, result_text, res):
    """Append every runner's jockey / trainer / finish from a settled result (builds 14-day form)."""
    done = set()
    if os.path.exists(CONN_LOG):
        for l in open(CONN_LOG, encoding="utf-8"):
            try: done.add(json.loads(l)["race_id"])
            except Exception: pass
    if race_id in done: return 0
    n = 0
    with open(CONN_LOG, "a", encoding="utf-8") as f:
        for x in res:
            c = result_connections(result_text, x["horse"])
            if not c: continue
            f.write(json.dumps(dict(race_id=race_id, date=date, code=code, horse=x["horse"], fp=x.get("finish_pos"), sp=x.get("sp_dec"),
                                    jockey=c.get("jockey"), trainer=c.get("trainer"))) + "\n"); n += 1
    return n


def cues(comment):
    c = (comment or "").lower()
    return [p for p in POS_CUES if p in c], [n for n in NEG_CUES if n in c]


# ------------------------------------------------------------------ the breakdown (pure; testable offline)
def analyse(horse, rows, today, frank=None, comment=None):
    """horse: {name, or_today, age}; rows: parse_form output (most recent first, BEFORE today only);
    today: {date, code, slug, going, furlongs, cls}; frank: {horses, runs, wins, places} or None."""
    amap = today.get("amap", {})
    code = today["code"]; same = [r for r in rows if r["code"] == code] or [r for r in rows if r["code"] in (("hurdle", "chase") if code != "flat" else ("flat",))]
    out = {"positives": [], "negatives": [], "notes": []}
    comp = {}
    # FORM
    f6 = same[:6]
    out["form_string"] = "-".join((str(r["finish_pos"]) if r["finish_pos"] else r["pos_token"]) for r in f6) or "no form"
    if f6:
        w = [0.35, 0.25, 0.17, 0.12, 0.07, 0.04][:len(f6)]
        comp["form"] = sum(wi * run_score(r) for wi, r in zip(w, f6)) / sum(w)
        wins6 = sum(1 for r in f6 if r["finish_pos"] == 1); pl6 = sum(1 for r in f6 if r["finish_pos"] and r["finish_pos"] <= 3)
        if pl6 >= 3: out["positives"].append(f"consistent: placed {pl6} of last {len(f6)}")
        if wins6: out["positives"].append(f"{wins6} win{'s' if wins6 > 1 else ''} in last {len(f6)}")
        if len(f6) >= 3 and all((r["finish_pos"] or 99) > (r["field"] or 0) / 2 for r in f6[:3]): out["negatives"].append("bottom half on each of last 3 runs")
    else:
        out["negatives"].append(f"no {code} form")

    def rec(sub, label, key):
        if not sub:
            out["notes"].append(f"untried {label}"); return
        runs = len(sub); w = sum(1 for r in sub if r["finish_pos"] == 1); p = sum(1 for r in sub if r["finish_pos"] and r["finish_pos"] <= 3)
        comp[key] = (p + 0.5 * w + 0.4) / (runs + 1.2)
        out[key + "_record"] = f"{runs} runs, {w} wins, {p} placed"
        if runs >= 2 and p / runs >= 0.5: out["positives"].append(f"proven {label} ({w}-{p} from {runs})")
        elif runs >= 3 and p == 0: out["negatives"].append(f"0 places from {runs} {label}")
    tg = today.get("going_grp")
    if not tg: out["notes"].append("going not known yet")
    if tg: rec([r for r in same if tg and ggrp(r["going"]) == tg], f"on {GNAME.get(tg, 'today’s going')}", "going")
    rec([r for r in rows if course_match(r["course"], today["slug"], amap) and (r["code"] == code or code != "flat" and r["code"] in ("hurdle", "chase"))], "at this track", "course")
    tf = today.get("furlongs"); tol = 1.0 if code == "flat" else 2.0
    rec([r for r in same if tf and furl(r["dist"]) and abs(furl(r["dist"]) - tf) <= tol], "at this trip", "trip")
    # MARK
    od = horse.get("or_today"); ors = [(r["date"], r["or_"], r) for r in same if r["or_"]]
    m = 0.5
    if od:
        win_ors = [o for _, o, r in ors if r["finish_pos"] == 1]
        pl_ors = [o for _, o, r in ors if r["finish_pos"] and r["finish_pos"] <= 3]
        yr = (dt.date.fromisoformat(today["date"]) - dt.timedelta(days=365)).isoformat()
        pl12 = [o for d, o, r in ors if d >= yr and r["finish_pos"] and r["finish_pos"] <= 3]
        out["mark"] = {"today": od, "last_run": ors[0][1] if ors else None, "last_win": win_ors[0] if win_ors else None,
                       "highest_win": max(win_ors) if win_ors else None, "best_placed_12m": max(pl12) if pl12 else None,
                       "highest_run_off": max(o for _, o, _ in ors) if ors else None}
        if win_ors:
            d_last = od - win_ors[0]
            if d_last <= 0: m += 0.20; out["positives"].append(f"on a winning mark: {od} vs last win off {win_ors[0]} ({-d_last} lb below)")
            elif d_last <= 3: m += 0.10; out["positives"].append(f"only {d_last} lb above last winning mark ({win_ors[0]})")
            elif od - max(win_ors) >= 7: m -= 0.15; out["negatives"].append(f"{od - max(win_ors)} lb above highest winning mark ({max(win_ors)})")
            if max(win_ors) >= od: out["positives"].append(f"has won off {max(win_ors)} or higher")
        else:
            out["notes"].append("yet to win a handicap off any mark" if ors else "no previous mark")
        if pl12 and max(pl12) > od:
            m += 0.15; out["positives"].append(f"placed off {max(pl12)} in the last year - runs {max(pl12) - od} lb lower today")
        if ors:
            ch = od - ors[0][1]; out["mark"]["change"] = ch
            if abs(ch) >= 10:
                out["mark"]["check"] = True
                out["notes"].append(f"mark change of {ch:+d} lb since last run is unusually large - needs checking, not used as evidence")
            elif ch <= -5: m -= 0.20; out["negatives"].append(f"dropped {-ch} lb since last run (backtest warning group)")
            elif ch < 0: m += 0.05; out["positives"].append(f"dropped {-ch} lb since last run")
            elif ch >= 5: out["notes"].append(f"raised {ch} lb since last run")
        comp["mark"] = max(0.0, min(1.0, m))
    else:
        out["notes"].append("no official rating found")
    # LAST RUN
    if same:
        lr = same[0]
        days = (dt.date.fromisoformat(today["date"]) - dt.date.fromisoformat(lr["date"])).days
        out["last_run"] = {"date": lr["date"], "course": lr["course"], "dist": lr["dist"], "going": lr["going"], "class": lr["cl"],
                           "pos": out["form_string"].split("-")[0], "field": lr["field"], "beaten": lr["beaten"], "or": lr["or_"],
                           "days": days, "comment": comment}
        comp["fresh"] = 0.5 if days < 7 else 0.75 if days <= 60 else 0.5 if days <= 120 else 0.3
        if days > 120: out["negatives"].append(f"off {days} days")
        if rows and rows[0]["code"] != code: out["notes"].append(f"switching back to {code} from {rows[0]['code']}")
        try:
            lc = int(re.search(r"\d", lr["cl"] or "").group()); tc = today.get("cls")
            if tc and lc and tc > lc: out["positives"].append(f"dropping in class (C{lc} to C{tc})")
            elif tc and lc and tc < lc: out["notes"].append(f"up in class (C{lc} to C{tc})")
        except Exception:
            pass
        if lr.get("finish_pos") and lr["finish_pos"] <= 3 and lr.get("beaten") and lr["beaten"] not in ("-",):
            out["notes"].append(f"beaten {lr['beaten']} l last time")
        if comment:
            pc, nc = cues(comment); comp["comment"] = max(0.0, min(1.0, 0.5 + 0.15 * len(pc) - 0.15 * len(nc)))
            if pc: out["positives"].append("last-run excuse/eye-catcher: " + ", ".join(pc))
            if nc: out["negatives"].append("last-run negatives: " + ", ".join(nc))
    # FRANKED
    if frank and frank.get("horses"):
        out["franked"] = frank
        comp["franked"] = max(0.0, min(1.0, 0.45 + 0.18 * frank["wins"] + 0.04 * frank["places"]))
        if frank["wins"]: out["positives"].append(f"last-run form franked: {frank['wins']} winner(s) since from {frank['horses']} horses around it")
        elif frank["runs"] >= 4: out["negatives"].append(f"last-run form not franked: 0 wins from {frank['runs']} runs since")
    # SCORE
    tot = sum(WEIGHTS.values())
    score = sum(WEIGHTS[k] * comp.get(k, 0.5) for k in WEIGHTS) / tot
    evid = sum(WEIGHTS[k] for k in WEIGHTS if k in comp) / tot
    out["components"] = {k: round(v, 2) for k, v in comp.items()}
    out["score"] = round(100 * (0.5 + (score - 0.5) * (0.4 + 0.6 * evid)), 1)
    out["evidence"] = round(100 * evid)
    out["conditions_right"] = sum(1 for k in ("going", "course", "trip") if comp.get(k, 0) >= 0.45)
    return out


# ------------------------------------------------------------------ live: freeze
def freeze(date, preview=False):
    os.makedirs(PRED, exist_ok=True)
    out_p = os.path.join(PRED, f"handicap_preview_{date}.json" if preview else f"handicap_{date}.json")
    if preview and os.path.exists(os.path.join(PRED, f"handicap_{date}.json")):
        print(f"[preview] {date} already locked - no preview needed"); return
    if os.path.exists(out_p):
        try: _n = len(json.load(open(out_p, encoding="utf-8")))
        except Exception: _n = 0
        if _n:
            print(f"[freeze] {out_p} exists - immutable, not overwriting"); return
        print(f"[freeze] {out_p} is empty - rebuilding")
    import raceiq_hurdle_fields as H
    import scorecard_today as SCT
    from crawl_hurdles_runner import make_playwright_fetcher
    import zoneinfo
    now = dt.datetime.now(zoneinfo.ZoneInfo("Europe/London"))
    amap_p = os.path.join(HERE, "course_abbrev_map.json")
    if not os.path.exists(amap_p): amap_p = os.path.join(HERE, "hurdle_data", "course_abbrev_map.json")
    amap = json.load(open(amap_p, encoding="utf-8")) if os.path.exists(amap_p) else {}
    from playwright.sync_api import sync_playwright
    races, prof, res_cache = [], {}, {}
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True); page = br.new_context(locale="en-GB").new_page()
        fetch = make_playwright_fetcher(page)
        links = []
        for url in (f"{BASE}/racecards/{date}", f"{BASE}/racecards"):
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_selector(f"a[href*='/racecards/{date}/']", timeout=20000)
            except Exception:
                pass
            page.wait_for_timeout(1500)
            hrefs = page.evaluate("() => Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href')).join('\\n')") or ""
            links = sorted(set(re.findall(r"/racecards/" + re.escape(date) + r"/[a-z0-9-]+/\d{3,4}", hrefs)))
            if links: break
        import crawl_hurdles as CH
        links = [l for l in links if not any(h in l.split("/")[3] for h in CH.FOREIGN_HINTS)]
        _NOT_UKIRE = ("happy-valley", "sha-tin", "meydan", "jebel-ali", "abu-dhabi", "saratoga", "la-teste", "chantilly", "deauville", "longchamp", "saint-cloud", "cagnes", "pau", "auteuil", "kranji", "flemington", "woodbine", "gulfstream", "santa-anita", "turffontein", "kenilworth")
        links = [l for l in links if l.split("/")[3] not in _NOT_UKIRE]
        print(f"[cards] {date}: {len(links)} UK/IRE races", flush=True)
        going_map = {}   # Racing Post removed (blocked); Timeform fallback below covers today
        if date == now.date().isoformat():
            for k, v in SCT.tf_going_map(page).items(): going_map.setdefault(k, v)
        try:
            import racing_api_pro as RAP
            pro_cards = RAP.racecards(date)
            print(f"[racing-api] {len(pro_cards)} races" if pro_cards else "[racing-api] not configured - RPR/TS/trainer form skipped", flush=True)
        except Exception as e:
            pro_cards = {}; print("[racing-api] failed:", e)
        t0 = time.time()
        import race_sectionals as RSX
        sec_cache = {}; _ck = {"done": False}
        def _sectionals_for(rp):
            """Racing TV result page -> SECTIONALS tab -> parsed table (cached per race)."""
            if rp in sec_cache: return sec_cache[rp]
            out = None
            try:
                page.goto(BASE + rp, wait_until="domcontentloaded", timeout=30000)
                try: page.get_by_text(re.compile(r"\d+\s*ran\.")).first.wait_for(timeout=12000)
                except Exception: pass
                if not _ck["done"]:
                    for sel in ("text=Accept", "button:has-text('Accept')"):
                        try: page.locator(sel).first.click(timeout=1500); break
                        except Exception: pass
                    _ck["done"] = True
                clicked = False
                for sel in ("text=SECTIONALS", "text=Sectionals"):
                    try: page.locator(sel).first.click(timeout=4000); clicked = True; break
                    except Exception: pass
                if clicked:
                    txt_ = ""
                    for _ in range(5):
                        page.wait_for_timeout(1000)
                        txt_ = page.evaluate("() => document.body.innerText") or ""
                        if "Total Time" in txt_ or "NO SECTIONALS" in txt_.upper(): break
                    out = RSX.parse_sectionals(txt_) if (RSX.parse_sectionals and "Total Time" in txt_) else None
            except Exception:
                out = None
            sec_cache[rp] = out
            return out
        for cp in links:
            hhmm = cp.split("/")[-1]
            if date == now.date().isoformat() and len(hhmm) in (3, 4):
                off = now.replace(hour=int(hhmm[:-2]), minute=int(hhmm[-2:]), second=0, microsecond=0)
                if off <= now + dt.timedelta(minutes=5): continue
            try:
                page.goto(BASE + cp, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_selector("a[href*='/profiles/horse/']", timeout=20000)
            except Exception:
                pass
            page.wait_for_timeout(1000)
            txt = (page.evaluate("() => document.body.innerText") or "") + "\n" + (page.evaluate(
                "() => Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href')).join('\\n')") or "")
            hm = re.search(r"\n([^\n]*\(Class \d\)[^\n]*|[^\n]*Handicap[^\n]*)\n", txt)
            header = hm.group(1).strip() if hm else ""
            if "handicap" not in header.lower(): continue
            code = code_of(header)
            if code == "nhflat": continue
            meta = H.parse_race_meta(txt, path=cp)
            slug = cp.split("/")[3]
            going = meta.get("going") or going_map.get(SCT.ckey(slug))
            if not going and code == "flat" and "allweather" in (header + txt[:3000]).lower().replace(" ", "").replace("-", ""):
                going = "Standard"
            cm = re.search(r"\(Class (\d)\)", header)
            today = dict(date=date, code=code, slug=slug, going=going, going_grp=ggrp(going) or ("AW" if "allweather" in txt[:3000].lower().replace("-", "").replace(" ", "") else None),
                         furlongs=furl(meta.get("distance")), cls=int(cm.group(1)) if cm else None, amap=amap)
            pps = list(dict.fromkeys(re.findall(r"/profiles/horse/[a-z0-9-]+", txt)))
            if len(pps) < 2: continue
            prices = SCT.extract_prices(txt, [SCT.slug_name(p) for p in pps])
            if len(pps) >= 5: prices = {k: v for k, v in prices.items() if not (v and v <= 1.25)}
            runners = []
            for pp in pps:
                if pp not in prof: prof[pp] = fetch(BASE + pp)
                ptxt = prof[pp]; hdr = H.parse_profile_header(ptxt) if ptxt else {}
                name = SCT.slug_name(pp)
                rows = [r for r in parse_form(ptxt) if r["date"] and r["date"] < date]
                comment, frank = None, None
                same = [r for r in rows if r["code"] == code] or rows
                def _frank(row):
                    """How the first 4 home (other than this horse) in `row`'s race have run since."""
                    rp_ = row.get("result_path")
                    if not rp_: return None, None
                    if rp_ not in res_cache: res_cache[rp_] = fetch(BASE + rp_)
                    rt_ = res_cache[rp_]
                    try:
                        res_ = H.extract_runners(rt_)
                    except Exception:
                        res_ = []
                    # first 4 home drive the score (unchanged); every other finisher is tracked too (since-runs only, capped for time)
                    oth = [r for r in res_ if r.get("profile_path") and r.get("profile_path") != pp and r.get("finish_pos") and r["finish_pos"] <= 4][:4]
                    extra_ = [r for r in res_ if r.get("profile_path") and r.get("profile_path") != pp and r not in oth][:8] if time.time() - t0 < 60 * 60 else []
                    fw = fp_ = fr = 0; winners = []; det = []
                    for o in oth:
                        op = o["profile_path"]
                        if op not in prof: prof[op] = fetch(BASE + op)
                        allr = parse_form(prof[op])
                        then = next((r for r in allr if r["date"] == row["date"]), None)
                        since = [r for r in allr if r["date"] and r["date"] > row["date"] and r["date"] < date]
                        fr += len(since); w_ = sum(1 for r in since if r["finish_pos"] == 1); fw += w_
                        p_ = sum(1 for r in since if r["finish_pos"] and r["finish_pos"] <= 3); fp_ += p_
                        if w_: winners.append(o.get("horse") or SCT.slug_name(op))
                        or_then = (then or {}).get("or_")
                        _fam = lambda c_: "flat" if c_ == "flat" else "jumps"
                        or_now = next((r["or_"] for r in since if r.get("or_") and _fam(r.get("code")) == _fam((then or {}).get("code") or code)), None)
                        det.append(dict(horse=o.get("horse") or SCT.slug_name(op), pos=o.get("finish_pos"), runs=len(since), wins=w_, places=p_,
                                        or_then=or_then, or_now=or_now, or_change=(or_now - or_then) if (or_now and or_then) else None,
                                        beaten=(then or {}).get("beaten"), weight=o.get("weight_lbs"), code_then=(then or {}).get("code"),
                                        cls_then=(then or {}).get("cl"), or_max=max([r["or_"] for r in since if r.get("or_")] or [0]) or None,
                                        since_runs=[dict(date=r["date"], pos=r.get("pos_token"), field=r.get("field"), code=r.get("code"),
                                                         course=r.get("course"), cl=r.get("cl"), going=r.get("going"), or_=r.get("or_"),
                                                         sp=r.get("sp_dec")) for r in sorted(since, key=lambda r: r["date"])][:6]))
                    for o in extra_:
                        op = o["profile_path"]
                        if op not in prof: prof[op] = fetch(BASE + op)
                        allr = parse_form(prof[op] or "")
                        then = next((r for r in allr if r["date"] == row["date"]), None)
                        since = [r for r in allr if r["date"] and r["date"] > row["date"] and r["date"] < date]
                        or_then = (then or {}).get("or_"); or_now = next((r["or_"] for r in since if r.get("or_")), None)
                        det.append(dict(horse=o.get("horse") or SCT.slug_name(op), pos=o.get("finish_pos"), pos_token=o.get("pos_token"), extra=True,
                                        runs=len(since), wins=sum(1 for r in since if r["finish_pos"] == 1),
                                        places=sum(1 for r in since if r["finish_pos"] and r["finish_pos"] <= 3),
                                        or_then=or_then, or_now=or_now, or_change=(or_now - or_then) if (or_now and or_then) else None,
                                        beaten=(then or {}).get("beaten"), code_then=(then or {}).get("code"), cls_then=(then or {}).get("cl"),
                                        or_max=max([r["or_"] for r in since if r.get("or_")] or [0]) or None,
                                        since_runs=[dict(date=r["date"], pos=r.get("pos_token"), field=r.get("field"), code=r.get("code"),
                                                         course=r.get("course"), cl=r.get("cl"), going=r.get("going"), or_=r.get("or_"),
                                                         sp=r.get("sp_dec")) for r in sorted(since, key=lambda r: r["date"])][:6]))
                    me_res = next((r for r in res_ if r.get("profile_path") == pp), {}) or {}
                    mine = dict(pos=row.get("finish_pos"), beaten=row.get("beaten"), field=row.get("field"), or_=row.get("or_"),
                                dist=row.get("dist"), weight=me_res.get("weight_lbs"))
                    return dict(horses=len(oth), runs=fr, wins=fw, places=fp_, winners=winners, date=row["date"], details=det, mine=mine), rt_
                last_conn = {}
                if same:
                    frank, rtxt = _frank(same[0])
                    if rtxt:
                        comment = last_run_comment(rtxt, name)
                        last_conn = result_connections(rtxt, name)
                frank2 = _frank(same[1])[0] if len(same) >= 2 else None
                style_comments = [dict(date=same[0]["date"], comment=comment)] if same and comment else []
                for r2 in same[1:3]:
                    rp2 = r2.get("result_path")
                    if not rp2: continue
                    if rp2 not in res_cache: res_cache[rp2] = fetch(BASE + rp2)
                    c2 = last_run_comment(res_cache[rp2], name)
                    if c2: style_comments.append(dict(date=r2["date"], comment=c2))
                a = analyse(dict(name=name, or_today=hdr.get("or_today"), age=hdr.get("age")), rows, today, frank, comment)
                a["style_comments"] = style_comments
                a["last_conn"] = last_conn
                # sectionals for up to the last 3 same-code runs (time-boxed so the lock always finishes)
                a["sectionals"] = []
                for k_, r2 in enumerate(same[:3]):
                    if not r2.get("result_path"): continue
                    if k_ > 0 and time.time() - t0 > 80 * 60: break
                    hs = RSX.horse_sectionals(_sectionals_for(r2["result_path"]), name)
                    if hs:
                        a["sectionals"].append(dict(date=r2["date"], course=r2.get("course"), dist=r2.get("dist"), going=r2.get("going"),
                                                    or_=r2.get("or_"), labels=RSX.classify(hs), **hs))
                # weight carried last time (result page) for the handicap & weight context
                try:
                    if same and same[0].get("result_path") in res_cache:
                        me_ = next((x for x in H.extract_runners(res_cache[same[0]["result_path"]]) if nk(x.get("horse")) == nk(name)), None)
                        if me_ and me_.get("weight_lbs"):
                            a["last_weight"] = dict(lbs=me_["weight_lbs"], claim=(last_conn or {}).get("claim") or 0, or_=same[0].get("or_"))
                except Exception:
                    pass
                if frank2 and frank2.get("horses"):
                    a["franked2"] = frank2
                    if frank2["wins"]: a["positives"].append(f"second-last run form franked: {frank2['wins']} winner(s) since from {frank2['horses']} horses around it")
                a["form_rows"] = [{k: r_.get(k) for k in ("date", "course", "dist", "going", "cl", "code", "pos_token", "finish_pos", "field", "beaten", "or_", "sp_dec", "fav", "jockey")}
                                  for r_ in rows[:12]]
                HR.annotate(a, name, code, amap)
                runners.append(dict(horse=name, profile=pp, age=hdr.get("age"), trainer=hdr.get("trainer"),
                                    morning_price=prices.get(SCT.nkey(name)), **a))
            try:
                import racecard_extras as RCX
                RCX.attach(runners, RCX.parse_card_runners(txt))
            except Exception as e:
                print("  (card extras failed:", e, ")")
            try:
                if pro_cards: RAP.attach(runners, meta.get("course"), meta.get("off_time"), pro_cards)
            except Exception as e:
                print("  (racing api failed:", e, ")")
            pred = HR.predict(runners)
            races.append(dict(race_id=f"{date}|{slug}|{hhmm}", date=date, course=meta.get("course"), time=meta.get("off_time"),
                              title=header, code=code, cls=today["cls"], distance=meta.get("distance"), going=going,
                              runners=runners, n=len(runners), prediction=pred, frozen_ts=dt.datetime.now().isoformat(timespec="seconds"),
                              score_version=SCORE_VERSION))
            print(f"  ok {meta.get('course')} {meta.get('off_time')} {code} handicap, {len(runners)} runners, selection {pred['selection']} "
                  f"({pred['selection_verdict']}, {pred['confidence']}) | {len(prof)} profiles, {(time.time() - t0) / 60:.0f} min", flush=True)
        br.close()
    if not races:
        print(f"[freeze] {date}: 0 handicaps (all off or no cards) - nothing saved, a later run can retry"); return
    try:   # running style saved on the locked card (12 Dec 2026) so course / pace checks can use it later
        for _r in races:
            for _h in _r.get("runners") or []:
                try: _h["style_info"] = HR.running_style(_h)
                except Exception: _h["style_info"] = None
    except Exception as e:
        print("  (style save failed:", e, ")")
    try:   # predicted odds + overpriced/short label, frozen with the card (fitted only on races already settled)
        import predicted_odds as PO
        _m = PO.load_model()
        if _m:
            for _r in races: PO.apply_race(_r, _m)
            _lab = [h["odds"]["label"] for _r in races for h in _r["runners"] if h.get("odds")]
            print(f"[odds] {len(_lab)} runners priced: {_lab.count('Looks overpriced')} look overpriced, {_lab.count('Shorter than it should be')} shorter than they should be")
    except Exception as e:
        print("  (predicted odds failed:", e, ")")
    try:   # live rules v7 from 24 Dec 2026 (v1 kept hidden on the card); v8 view for the banner
        import live_rules as LR
        if date >= LR.LIVE_FROM:
            for _r in races: LR.apply(_r)
            print(f"[rules] {LR.LIVE_VERSION} applied to {len(races)} races (v1 kept as prediction_v1)")
    except Exception as e:
        print("  (live rules failed - card keeps v1:", e, ")")
    json.dump(races, open(out_p, "w", encoding="utf-8"), indent=1)
    print(f"[freeze] {date}: {len(races)} handicaps -> {out_p}")


# ------------------------------------------------------------------ settle + report
def settled_ids():
    if not os.path.exists(LOG): return set()
    return {json.loads(l)["race_id"] for l in open(LOG, encoding="utf-8") if l.strip()}


# ------------------------------------------------------------------ live running-style history (every runner, every code)
STYLE_LIVE = os.path.join(HERE, "style_history_live.json")


def save_styles(race_id, date, code, comments, pace_forecast=None, pace_actual=None):
    """Store each runner's early position read from its result comment. Builds a style history for flat
    and chase horses too (sectionals only cover hurdles)."""
    import handicap_review as _HR
    d = json.load(open(STYLE_LIVE, encoding="utf-8")) if os.path.exists(STYLE_LIVE) else {"horses": {}, "pace": []}
    H_ = d.setdefault("horses", {})
    for horse, c in (comments or {}).items():
        s = _HR.style_from_comment(c)
        if not s: continue
        k = nk(horse); runs = H_.setdefault(k, [])
        if any(r[0] == date and r[2] == code for r in runs): continue
        runs.append([date, s, code]); runs.sort(); H_[k] = runs[-10:]
    if pace_forecast and pace_forecast != "unknown" and pace_actual:
        d.setdefault("pace", [])
        if not any(p["race_id"] == race_id for p in d["pace"]):
            d["pace"].append(dict(race_id=race_id, date=date, code=code, forecast=pace_forecast, actual=pace_actual))
    json.dump(d, open(STYLE_LIVE, "w", encoding="utf-8"))


def settle(date):
    p = os.path.join(PRED, f"handicap_{date}.json")
    if not os.path.exists(p): print("no frozen handicap file for", date); return
    races = json.load(open(p, encoding="utf-8")); done = settled_ids()
    todo = [r for r in races if r["race_id"] not in done]
    if not todo: print("[settle]", date, "nothing to do"); return
    import raceiq_hurdle_fields as H
    from crawl_hurdles_runner import make_playwright_fetcher
    from playwright.sync_api import sync_playwright
    n = 0
    with sync_playwright() as pw, open(LOG, "a", encoding="utf-8") as out:
        br = pw.chromium.launch(headless=True); fetch = make_playwright_fetcher(br.new_context(locale="en-GB").new_page())
        for r in todo:
            d, c, t = r["race_id"].split("|")
            rtxt = fetch(f"{BASE}/results/{d}/{c}/{t}")
            res = H.extract_runners(rtxt)
            try:
                if res and any(x.get("finish_pos") == 1 for x in res): log_connections(r["race_id"], d, r.get("code"), rtxt, res)
            except Exception as e:
                print("  (connections log failed:", e, ")")
            if not res or not any(x.get("finish_pos") == 1 for x in res): print("  not settled yet:", r["race_id"]); continue
            R = {nk(x["horse"]): x for x in res}
            Rp = {x["profile_path"].rsplit("/", 1)[-1]: x for x in res if x.get("profile_path")}   # stable horse ID
            rows = []
            try:
                import handicap_assess as HA
                HA.enrich_race(r); _xt = lambda h: HA.learn_tags(h, r)
            except Exception:
                _xt = lambda h: []
            for h in r["runners"]:
                _pid = (h.get("profile") or "").rsplit("/", 1)[-1]
                x = (Rp.get(_pid) if _pid else None) or R.get(nk(h["horse"]))
                if x is None: continue
                rows.append(dict(horse=h["horse"], rank=h["rank"], verdict=h.get("verdict"), tags=h.get("tags", []) + _xt(h),
                                 v1_rank=(h.get("v1") or {}).get("rank"), v1_verdict=(h.get("v1") or {}).get("verdict"),
                                 review_points=h.get("review_points"), index=h.get("score"), sp=x.get("sp_dec"), fp=x.get("finish_pos"), race_id=r["race_id"]))
            if not rows: continue
            try:
                import handicap_assess as HA2
                cms = {x["horse"]: last_run_comment(rtxt, x["horse"]) for x in res}
                review = HA2.post_race_review(r, [dict(horse=x["horse"], fp=x.get("finish_pos"), sp=x.get("sp_dec")) for x in res], cms)
                try:
                    save_styles(r["race_id"], d, r.get("code"), cms, (review or {}).get("pace_forecast"), (review or {}).get("pace_actual"))
                except Exception as e:
                    print("  (style save failed:", e, ")")
            except Exception as e:
                print("  (review failed:", e, ")"); review = None
            ran = len(res)
            selname = (r.get("prediction") or {}).get("selection")
            top = next((q for q in rows if q["horse"] == selname), None) or min(rows, key=lambda q: q["rank"])
            pl_places = 2 if ran <= 7 else 3 if ran <= 15 else 4
            sps = [q for q in rows if isinstance(q["sp"], (int, float))]
            fav = min(sps, key=lambda q: q["sp"]) if sps else None
            out.write(json.dumps(dict(race_id=r["race_id"], date=d, code=r["code"], ran=ran, top=top["horse"], top_score=top.get("index"),
                                      top_sp=top["sp"], top_fp=top["fp"], top_won=top["fp"] == 1, top_placed=bool(top["fp"]) and top["fp"] <= pl_places,
                                      fav_won=bool(fav) and fav["fp"] == 1, fav_sp=fav["sp"] if fav else None, fav=fav["horse"] if fav else None,
                                      winner=next((q["horse"] for q in rows if q["fp"] == 1), None), winner_sp=next((q["sp"] for q in rows if q["fp"] == 1), None), runners=rows,
                                      selection_verdict=(r.get("prediction") or {}).get("selection_verdict"),
                                      confidence=(r.get("prediction") or {}).get("confidence"),
                                      prediction_version=(r.get("prediction") or {}).get("version"),
                                      top_v1=(r.get("prediction_v1") or {}).get("selection"), rules="v7" if r.get("prediction_v1") else "v1",
                                      post_race=HR.post_race_text(r, rows), review=review,
                                      score_version=r.get("score_version"))) + "\n")
            n += 1
        br.close()
    print(f"[settle] {date}: {n} handicaps settled")
    L = HR.learn(LOG, LESSONS); print(f"[learn] {L['races']} races, {L['settled_runners']} runners in the lessons table")
    report()


def resettle(date):
    """Drop this date's settled rows (e.g. settled before reviews existed) and settle it again."""
    if os.path.exists(LOG):
        keep = [l for l in open(LOG, encoding="utf-8") if l.strip() and json.loads(l).get("date") != date]
        open(LOG, "w", encoding="utf-8").writelines(keep)
    settle(date)


def settle_recent():
    import zoneinfo
    now = dt.datetime.now(zoneinfo.ZoneInfo("Europe/London"))
    for k in range(0, 5):
        d = (now.date() - dt.timedelta(days=k)).isoformat()
        if k == 0 and now.hour < 21: continue
        if os.path.exists(os.path.join(PRED, f"handicap_{d}.json")):
            rows = [json.loads(l) for l in open(LOG, encoding="utf-8") if l.strip()] if os.path.exists(LOG) else []
            if any(r.get("date") == d and not r.get("review") for r in rows): resettle(d)
            else: settle(d)


def report():
    rows = [json.loads(l) for l in open(LOG, encoding="utf-8") if l.strip()] if os.path.exists(LOG) else []
    if not rows: print("no settled handicaps yet"); return
    for grp in ("ALL", "flat", "hurdle", "chase"):
        rs = [r for r in rows if grp == "ALL" or r["code"] == grp]
        if not rs: continue
        n = len(rs); p = [((r["top_sp"] - 1) if r["top_won"] else -1) for r in rs if isinstance(r["top_sp"], (int, float))]
        rnd = sum(1 / r["ran"] for r in rs) / n
        print(f"{grp}: {n} races | top-rated won {100 * sum(r['top_won'] for r in rs) / n:.1f}% (random {100 * rnd:.1f}%), placed "
              f"{100 * sum(r['top_placed'] for r in rs) / n:.1f}% | EUR10 P/L {10 * sum(p):.0f}, ROI {100 * sum(p) / len(p) if p else 0:.1f}% | "
              f"favourite won {100 * sum(r['fav_won'] for r in rs) / n:.1f}%")
    for c in ("strong", "open race", "no selection"):
        rs = [r for r in rows if r.get("confidence") == c]
        if rs:
            p = [((r["top_sp"] - 1) if r["top_won"] else -1) for r in rs if isinstance(r["top_sp"], (int, float))]
            print(f"  selection confidence '{c}': {len(rs)} races, won {100 * sum(r['top_won'] for r in rs) / len(rs):.1f}%, "
                  f"placed {100 * sum(r['top_placed'] for r in rs) / len(rs):.1f}%, ROI {100 * sum(p) / len(p) if p else 0:.1f}%")


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--freeze" in a:
        i = a.index("--freeze"); d = a[i + 1] if len(a) > i + 1 and not a[i + 1].startswith("--") else None
        if not d:
            import zoneinfo; d = dt.datetime.now(zoneinfo.ZoneInfo("Europe/London")).date().isoformat()
        freeze(d)
    elif "--preview" in a:
        i = a.index("--preview"); d = a[i + 1] if len(a) > i + 1 and not a[i + 1].startswith("--") else None
        if not d:
            import zoneinfo; d = (dt.datetime.now(zoneinfo.ZoneInfo("Europe/London")).date() + dt.timedelta(days=1)).isoformat()
        freeze(d, preview=True)
    elif "--settle" in a: settle(a[a.index("--settle") + 1])
    elif "--settle-recent" in a: settle_recent()
    elif "--resettle" in a: resettle(a[a.index("--resettle") + 1])
    elif "--report" in a: report()
    elif "--learn" in a:
        L = HR.learn(LOG, LESSONS)
        for d in L["table"][:40]: print(d)
    else: print(__doc__)
