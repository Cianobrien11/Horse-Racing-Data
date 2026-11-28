"""scorecard_settle.py - settle frozen scorecard picks after racing, and report the forward record.
Usage:  python scorecard_settle.py 2026-10-28     (settle that date; run in the evening)
        python scorecard_settle.py --report       (forward record so far, UK / Ireland split)
Reads predictions/scorecard_<date>.json (frozen by scorecard_today.py before racing),
fetches each result page, appends one row per race to scorecard_forward_log.jsonl.
Records: top pick win / top 3 / top half, EUR10 at SP, and the SP favourite on the same races.
"""
import sys, os, re, json, datetime as dt
from collections import defaultdict
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import raceiq_hurdle_fields as H
import crawl_hurdles as CH
LOG = os.path.join(HERE, "scorecard_forward_log.jsonl")
BASE = "https://www.racingtv.com"

HIST = os.path.join(HERE, "hurdle_data", "raceiq_history.json")
IQ_KEYS = ("jumpidx", "lgj_lengths", "topspd_mph", "spdlost_mph", "entryspd_mph")

def add_history(date, iq_block):
    """Append each runner's Race IQ figures from a settled race to the compact history,
    so tomorrow's scorecards use today's runs (keeps the last 6 runs per horse)."""
    if not iq_block or not os.path.exists(HIST): return
    data = json.load(open(HIST, encoding="utf-8")); hz = data["horses"]
    for name, iq in iq_block.items():
        v = {m: iq[m] for m in IQ_KEYS if isinstance(iq, dict) and iq.get(m) is not None}
        if not v: continue
        k = re.sub(r"\s*\([A-Z]{2,3}\)", "", str(name)).strip().lower()
        runs = [r for r in hz.get(k, []) if r[0] != date] + [[date, v]]
        hz[k] = sorted(runs, key=lambda r: r[0])[-6:]
    data["updated"] = dt.datetime.now().isoformat(timespec="seconds")
    json.dump(data, open(HIST, "w", encoding="utf-8"), separators=(",", ":"))

def done_keys():
    if not os.path.exists(LOG): return set()
    return {json.loads(l)["race_id"] for l in open(LOG, encoding="utf-8") if l.strip()}

def settle(date):
    pj = os.path.join(HERE, "predictions", f"scorecard_{date}.json")
    if not os.path.exists(pj):
        print("no frozen scorecard for", date); return
    rows = json.load(open(pj, encoding="utf-8"))
    by = defaultdict(list)
    for r in rows: by[r["race_id"]].append(r)
    done = done_keys(); n = 0
    from playwright.sync_api import sync_playwright
    from crawl_hurdles_runner import make_playwright_fetcher
    with sync_playwright() as pw, open(LOG, "a", encoding="utf-8") as out:
        br = pw.chromium.launch(headless=True); fetch = make_playwright_fetcher(br.new_context(locale="en-GB").new_page())
        for rid, rs in by.items():
            if rid in done: continue
            d, course, t = rid.split("|")
            rtxt = fetch(f"{BASE}/results/{d}/{course}/{t}")
            res = H.extract_runners(rtxt)
            try:
                import handicap_breakdown as _HB
                if res and any(x.get("finish_pos") == 1 for x in res): _HB.log_connections(rid, d, "hurdle", rtxt, res)
            except Exception as e:
                print("  (connections log failed:", e, ")")
            try:
                add_history(d, H.parse_raceiq_jumps_block(rtxt))
            except Exception as e:
                print("  (history not updated:", e, ")")
            if not res or not any(x.get("finish_pos") == 1 for x in res):
                print("  not settled yet / no result:", rid); continue
            R = {CH._norm(x["horse"]): x for x in res}
            ran = len(res); half = ran // 2
            top = min(rs, key=lambda r: r["rank"]); tr = R.get(CH._norm(top["horse"]))
            if tr is None:
                print("  top pick not in result (non-runner?):", rid, top["horse"]); continue
            fp = tr.get("finish_pos"); sp = tr.get("sp_dec")
            sps = [x for x in res if isinstance(x.get("sp_dec"), (int, float)) and x["sp_dec"] > 1]
            fav = min(sps, key=lambda x: x["sp_dec"]) if sps else None
            pnl = lambda won, s: (10 * (s - 1) if won else -10.0) if isinstance(s, (int, float)) and s > 1 else None
            out.write(json.dumps(dict(race_id=rid, date=d, country=top["country"], type=top["type"], runners=ran,
                pick=top["horse"], score=top["score"], win_pct=top["win_pct"], fair_odds=top["fair_odds"], sp=sp,
                finish=fp or tr.get("pos_token"), won=fp == 1, top3=bool(fp) and fp <= 3, top_half=bool(fp) and fp <= half,
                pnl=pnl(fp == 1, sp), fav=fav["horse"] if fav else None, fav_won=bool(fav) and fav.get("finish_pos") == 1,
                fav_top_half=bool(fav) and bool(fav.get("finish_pos")) and fav["finish_pos"] <= half,
                fav_pnl=pnl(fav.get("finish_pos") == 1, fav["sp_dec"]) if fav else None,
                morning_price=top.get("morning_price"),
                winner=next((x["horse"] for x in res if x.get("finish_pos") == 1), None),
                winner_sp=next((x.get("sp_dec") for x in res if x.get("finish_pos") == 1), None),
                course=top.get("course"), time=top.get("time"),
                rule_skip4=bool(top.get("rule_skip4")), rule_ire_skip3=bool(top.get("rule_ire_skip3")),
                rule_fav_narrowed=bool(top.get("rule_fav_narrowed")),
                rule_bias_prominent=bool(top.get("rule_bias_prominent")), course_led_pct=top.get("course_led_pct"),
                adj_top=(max(rs, key=lambda r: r.get("adj_score", r["score"]))["horse"] if rs else None),
                adj_top_won=bool(R.get(CH._norm(max(rs, key=lambda r: r.get("adj_score", r["score"]))["horse"]), {}).get("finish_pos") == 1),
                holdup_bets=[dict(rule=rule, horse=h["horse"], sp=(R.get(CH._norm(h["horse"])) or {}).get("sp_dec"),
                                  finish=(R.get(CH._norm(h["horse"])) or {}).get("finish_pos"))
                             for h in rs for rule in ("rule_holdup_fair", "rule_holdup_3m", "rule_drop_1to4", "rule_drop_5plus") if h.get(rule)
                             and CH._norm(h["horse"]) in R],
                settled_ts=dt.datetime.now().isoformat(timespec="seconds"))) + "\n")
            n += 1
        br.close()
    print(f"[settle] {date}: {n} races settled -> {LOG}")

def report():
    rows = [json.loads(l) for l in open(LOG, encoding="utf-8") if l.strip()] if os.path.exists(LOG) else []
    if not rows:
        print("no settled races yet"); return
    for g in ("ALL", "ENG", "IRE"):
        rs = [r for r in rows if g == "ALL" or r["country"] == g]
        if not rs: continue
        n = len(rs); p = [r["pnl"] for r in rs if r["pnl"] is not None]; fp = [r["fav_pnl"] for r in rs if r["fav_pnl"] is not None]
        rand = sum((r["runners"] // 2) / r["runners"] for r in rs) / n
        print(f"{g}: {n} races | top pick: top half {100*sum(r['top_half'] for r in rs)/n:.1f}% (random {100*rand:.1f}%), "
              f"win {100*sum(r['won'] for r in rs)/n:.1f}%, top3 {100*sum(r['top3'] for r in rs)/n:.1f}%, "
              f"P/L EUR{sum(p):.0f} ROI {100*sum(p)/(10*len(p)) if p else 0:.1f}% | favourite: top half "
              f"{100*sum(r['fav_top_half'] for r in rs)/n:.1f}%, win {100*sum(r['fav_won'] for r in rs)/n:.1f}%, "
              f"ROI {100*sum(fp)/(10*len(fp)) if fp else 0:.1f}%")
    for rule, lab in (("rule_skip4", "All races: top pick 4/1 or shorter (morning)"),
                      ("rule_ire_skip3", "Ireland: top pick 3/1 or shorter (morning)"),
                      ("rule_fav_narrowed", "Top pick = fav 6/4 or shorter, not UK hcap, 7+ runners, <3m"),
                      ("rule_bias_prominent", "Top pick predicted Leader/Prominent at a front-runner-bias course (55%+)")):
        rs = [r for r in rows if r.get(rule)]
        if not rs:
            print(f"{lab}: no bets yet"); continue
        p = [r["pnl"] for r in rs if r["pnl"] is not None]
        print(f"{lab}: {len(rs)} bets, top half {100*sum(r['top_half'] for r in rs)/len(rs):.1f}%, "
              f"win {100*sum(r['won'] for r in rs)/len(rs):.1f}%, P/L EUR{sum(p):.0f}, ROI {100*sum(p)/(10*len(p)) if p else 0:.1f}% (at SP)")
    for rule, lab in (("rule_holdup_fair", "Hold-up types at fairer courses (all qualifying runners)"),
                      ("rule_holdup_3m", "Hold-up types at 3m+ (all qualifying runners)"),
                      ("rule_drop_1to4", "Handicap: dropped 1-4 lbs since last run"),
                      ("rule_drop_5plus", "Handicap: dropped 5+ lbs (WARNING group)")):
        b = [x for r in rows for x in r.get("holdup_bets", []) if x["rule"] == rule and isinstance(x.get("sp"), (int, float))]
        if not b:
            print(f"{lab}: no bets yet"); continue
        p = [(x["sp"] - 1) * 10 if x["finish"] == 1 else -10 for x in b]
        print(f"{lab}: {len(b)} bets, win {100*sum(x['finish'] == 1 for x in b)/len(b):.1f}%, P/L EUR{sum(p):.0f}, ROI {100*sum(p)/(10*len(p)):.1f}% (at SP)")
    uk = [r for r in rows if r["country"] == "ENG" and "adj_top_won" in r]
    if uk:
        print(f"UK price-adjusted top pick: {len(uk)} races, win {100*sum(r['adj_top_won'] for r in uk)/len(uk):.1f}%")

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--report": report()
    elif len(sys.argv) > 1: settle(sys.argv[1]); report()
    else: print(__doc__)
