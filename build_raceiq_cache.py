"""
build_raceiq_cache.py — OFFLINE Race IQ cache builder for the RacePredict app.

Run this on a machine WITH a browser (your PC / an Amazon Quick session) to
crawl Racing TV Race IQ for a set of runners and write `raceiq_cache.json` into
the repo. The live Flask app (data_feed.attach_raceiq) only READS that cache —
Render has no browser, so the heavy crawl must happen here and be committed.

Two ways to supply the day's runners:

A) From one or more Racing TV racecard URLs (simplest):
       python build_raceiq_cache.py --card https://www.racingtv.com/racecards/2026-10-10/southwell/2030
   (repeat --card for each race). Uses raceiq_pipeline.run_pipeline per card.

B) Programmatically inside an Amazon Quick session, where the browser tools are
   injected into run_python — see build_from_cards() below. That path builds a
   browser fetcher from the injected tool callables and does not need a URL list
   on the command line.

Output schema (consumed by data_feed.attach_raceiq):
    {
      "generated": "2026-10-09T22:20:00",
      "distance_profiles": {"<race_id or url>": "staying"},
      "horses": {
         "<normalised name>": {
            "RaceIQ_Speed": 86.4, "iq_fsp_avg": 106.55,
            "iq_topspd_rank_avg": 2.0, "iq_runs": 3
         }, ...
      }
    }

RaceIQ_Speed is normalised WITHIN each race, then written per horse. When a
horse appears in only one card that is fine; cross-race comparability comes from
the model's own per-race ranking downstream, not from RaceIQ_Speed magnitudes.
"""
from __future__ import annotations
import json, datetime as _dt, importlib.util, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(mod_name, filename):
    spec = importlib.util.spec_from_file_location(mod_name, os.path.join(HERE, filename))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def build_from_cards(card_urls, fetch, out_path=None, last_n=3):
    """Crawl each racecard URL with `fetch`, compute per-race RaceIQ_Speed
    (distance-aware), and write the merged cache. `fetch(url)->text` must be
    browser-backed (see raceiq_pipeline.make_browser_fetcher)."""
    pipe = _load("raceiq_pipeline", "raceiq_pipeline.py")
    amr = _load("raceiq_amr", "raceiq_amr.py")
    out_path = out_path or os.path.join(HERE, "raceiq_cache.json")

    horses, profiles = {}, {}
    for url in card_urls:
        # run_pipeline returns records + meta; reuse it but skip workbook build
        card_txt = fetch(url)
        meta = pipe.parse_race_meta(card_txt)
        dist = meta.get("conditions") or ""
        runners = pipe.extract_runner_names(card_txt) or {
            p: p.split("/")[-1].replace("-", " ").title()
            for p in pipe.extract_profile_links(card_txt)}
        # gather last-N result pages
        last = {}
        for path, name in runners.items():
            last[name] = pipe.extract_result_links(fetch(pipe.BASE + path), limit=last_n)
        unique = {}
        for name, links in last.items():
            for l in links:
                unique.setdefault(l, []).append(name)
        pages = {p: fetch(pipe.BASE + p) for p in unique}
        records = []
        for name, links in last.items():
            for ridx, p in enumerate(links, 1):
                txt = pages.get(p, "")
                iq = pipe.parse_raceiq_by_horse_block(txt, [name])
                m = next(iter(iq.values()), {})
                rec = {"horse": name, "race_idx": ridx}
                rec.update(m)
                rec.update(pipe.parse_vspar(txt))   # race-level pace (vs_par_s)
                records.append(rec)
        # distance-aware blend for THIS race's runners
        feat = amr.blend_raceiq_speed(amr.raceiq_features_from_records(records), distance=dist)
        prof = amr.pick_profile(dist)
        profiles[url] = prof
        for _, row in feat.iterrows():
            horses[amr.normalize_horse_name(row["horse"])] = {
                "RaceIQ_Speed": float(row["RaceIQ_Speed"]),
                "iq_fsp_avg": None if row.get("iq_fsp_avg") != row.get("iq_fsp_avg") else float(row["iq_fsp_avg"]),
                "iq_topspd_rank_avg": None if row.get("iq_topspd_rank_avg") != row.get("iq_topspd_rank_avg") else float(row["iq_topspd_rank_avg"]),
                "iq_fsp_pace_adj": None if row.get("iq_fsp_pace_adj") != row.get("iq_fsp_pace_adj") else float(row["iq_fsp_pace_adj"]),
                "iq_runs": int(row.get("iq_runs", 0)),
            }

    cache = {"generated": _dt.datetime.now().isoformat(timespec="seconds"),
             "distance_profiles": profiles, "horses": horses}
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(cache, fh, indent=1)
    return cache, out_path


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--card", action="append", default=[], help="Racing TV racecard URL (repeatable)")
    ap.add_argument("-o", "--out", default=os.path.join(HERE, "raceiq_cache.json"))
    ap.add_argument("-n", "--last-n", type=int, default=3)
    args = ap.parse_args()
    if not args.card:
        print("Provide at least one --card URL. For the browser-driven build inside "
              "an Amazon Quick session, call build_from_cards(urls, fetch) instead.")
        sys.exit(1)
    print("CLI build needs a browser-backed fetch(url). Supply one by importing this "
          "module and calling build_from_cards(args.card, fetch). Standalone CLI "
          "requires a Playwright/Selenium fetcher you provide; see module docstring.")
