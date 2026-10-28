"""Full-year Test 7: all 54 formulas x bucket x country on _consolidated_full_clean.json.
Run: python run_test7_full.py   -> hurdle_data/_test7_full.json + Hurdle_Test7_Full.xlsx"""
import json, os
import hurdle_formulas as HF
import hurdle_eval as E
R = os.path.dirname(os.path.abspath(__file__))
c = json.load(open(os.path.join(R, "hurdle_data", "_consolidated_full_clean.json"), encoding="utf-8"))
OR_COMPS = {"rating_today", "rating_prior", "rating_trend", "mark_change"}
res = []
for bk in ("handicap", "graded"):
    for cty in ("ENG", "IRE", None):
        rr = E.build_races_runners(c["races"], c["runners"], bucket=bk, country=cty)
        if len(rr) < 20:
            continue
        tr, te = E.time_split(rr)
        mk = E.market_benchmark(rr)
        mkt = E.market_benchmark(te)
        for fid, w in HF.FORMULAS.items():
            m = E.evaluate_formula(rr, fid)
            if not m:
                continue
            mt = E.evaluate_formula(te, fid) or {}
            k = round(m["win_top1"] * m["races"])
            res.append(dict(bucket=bk, country=cty or "ALL", formula=fid, or_leak=bool(OR_COMPS & set(w)),
                            races=m["races"], win=m["win_top1"], base=m["field_adj_baseline"], edge=m["edge_vs_baseline"],
                            top3=m["win_top3"], mrr=m["mrr"], roi=m["roi_sp"], bets=m["roi_n_bets"],
                            test_races=mt.get("races"), test_edge=mt.get("edge_vs_baseline"), test_roi=mt.get("roi_sp"),
                            p=E.approx_p_from_wilson(k, m["races"], m["field_adj_baseline"]),
                            market_roi=mk, market_roi_test=mkt))
        print(bk, cty or "ALL", len(rr), "races done", flush=True)
# Holm within each bucket x country, clean formulas only
groups = {}
for r in res:
    if not r["or_leak"]:
        groups.setdefault((r["bucket"], r["country"]), {})[r["formula"]] = r["p"]
for (bk, cty), pv in groups.items():
    sig = E.holm_correction(pv)
    for r in res:
        if r["bucket"] == bk and r["country"] == cty and r["formula"] in sig:
            r["holm_sig"] = sig[r["formula"]]
json.dump(res, open(os.path.join(R, "hurdle_data", "_test7_full.json"), "w", encoding="utf-8"), indent=1)
try:
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "Test7 full year"
    cols = ["bucket", "country", "formula", "or_leak", "races", "win", "base", "edge", "top3", "mrr", "roi", "bets",
            "test_races", "test_edge", "test_roi", "market_roi", "market_roi_test", "p", "holm_sig"]
    ws.append(cols)
    for r in sorted(res, key=lambda r: (r["bucket"], r["country"], -(r["roi"] or -9))):
        ws.append([r.get(k) for k in cols])
    ws.freeze_panes = "A2"
    wb.save(os.path.join(R, "Hurdle_Test7_Full.xlsx"))
except Exception as ex:
    print("excel skipped:", ex)
print("DONE", len(res), "rows")
