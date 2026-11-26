"""
crawl_hurdles.py — dedicated Racing TV crawler for the HURDLE backtest.

Standalone pipeline, separate from the live AW daily automation
(crawl_raceiq_ci.py) so it can't disturb it. Reuses the link-discovery +
browser-fetcher contract, but ALL parsing is delegated to raceiq_hurdle_fields
(INNERTEXT-FIRST — validated against raw document.body.innerText the Playwright
runner feeds, not browser_read_page markdown).

Per day in [start, end]:
  1. Discover result links for UK+IRE meetings (skip foreign cards).
  2. Per race: fetch result page, classify. Keep hurdles. bucket = handicap |
     graded | other. STORE_OTHER toggles storing 'other' hurdles.
  3. Per runner: fetch profile once (cached), parse header (age/OR/days),
     Records (career hurdle starts/wins/places), Form rows (recency + jumping
     record + OR trajectory), and the result page's jumps Race IQ block.
     Jurisdiction (IRE/ENG) comes from the profile's racecourse href.
  4. Write one resumable JSON shard per day under out_dir/.

Pure harvest-to-disk; NOT wired into data_feed.py or the live app.
"""
from __future__ import annotations
import os, re, json, datetime as _dt

BASE = "https://www.racingtv.com"
FOREIGN_HINTS = ("bahrain", "sakhir", "vaal", "kenilworth", "turffontein", "greyville", "scottsville", "fairview", "durbanville", "flamingo-park", "hollywoodbets", "doha", "al-rayyan", "riyadh", "king-abdulaziz", "jebel-ali", "happy-valley", "sha-tin", "kranji", "meydan", "abu-dhabi", "meydan", "jebel-ali", "la-teste", "la-teste-de-buch", "south-africa", "france", "usa", "australia", "japan", "uae",
                 "hong-kong", "longchamp", "keeneland", "fairview", "deauville",
                 "chantilly", "saint-cloud", "meydan",
                 # French jumps/flat tracks observed leaking into the UK/IRE crawl
                 # (slugs carry no country suffix, so list them explicitly):
                 "auteuil", "pau", "fontainebleau", "compiegne", "enghien",
                 "cagnes-sur-mer", "bordeaux", "toulouse", "lyon", "nantes",
                 "angers", "vichy", "clairefontaine", "dieppe", "le-lion-dangers",
                 # other foreign slugs that can appear on the results index:
                 "turffontein", "durbanville", "kenilworth", "greyville",
                 "del-mar", "saratoga", "gulfstream", "santa-anita", "woodbine")


def make_fetcher(navigate, read_page, wait=None, wait_text="RACEiQ COMPARISON", wait_ms=8000):
    """fetch(url)->text from injected browser tools (markdown path, used when
    orchestrated via Amazon Quick). The standalone runner builds its OWN
    innerText fetcher — both feed the same innerText-tolerant parsers."""
    def fetch(url):
        txt = ""
        for _ in range(2):
            navigate(url=url)
            if wait is not None:
                try:
                    wait(condition="text_visible", text=wait_text, timeout=wait_ms)
                except Exception:
                    pass
            try:
                r = read_page()
                txt = (r.get("text") or r.get("raw_text") or "") if isinstance(r, dict) else str(r)
            except Exception:
                txt = ""
            if any(k in txt for k in ("By Horse", "RACEiQ", "/results/", "/profiles/horse/", "FORM", "ran.")):
                break
        return txt
    return fetch


def discover_hurdle_result_links(fetch, date):
    """Result-page paths for UK+IRE meetings on `date` (foreign skipped)."""
    idx = fetch(f"{BASE}/results/{date}")
    links = re.findall(r"/results/" + re.escape(date) + r"/[a-z-]+/\d{3,4}", idx)
    keep = []
    for l in sorted(set(links)):
        course_slug = l.split("/")[3]
        if any(h in course_slug for h in FOREIGN_HINTS):
            continue
        keep.append(l)
    return keep


def _norm(name):
    s = re.sub(r"\s*\((?:IRE|GB|USA|FR|GER|JPN|AUS|NZ|CAN|SAF|UAE|ITY|UK|United Kingdom|Ireland|France)\)",
               "", str(name or ""), flags=re.I)
    s = s.replace("'", "").replace("\u2019", "")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s.lower())).strip()


def crawl_day(fetch, date, out_dir, store_other=True, profile_cache=None,
              last_n_form=6, progress=print):
    """Crawl all UK+IRE hurdle races on `date`, write a resumable per-day shard.
    All parsing delegated to raceiq_hurdle_fields (innerText-first)."""
    import importlib
    import raceiq_hurdle_fields as H
    importlib.reload(H)

    os.makedirs(out_dir, exist_ok=True)
    shard = os.path.join(out_dir, f"hurdles_{date}.json")
    if os.path.exists(shard):
        progress(f"[skip] {date}: shard exists")
        with open(shard, encoding="utf-8") as fh:
            return json.load(fh)

    profile_cache = profile_cache if profile_cache is not None else {}
    links = discover_hurdle_result_links(fetch, date)
    progress(f"[discover] {date}: {len(links)} UK/IRE races")

    races, runner_rows, kept = [], [], 0
    fetched_ok = 0   # result pages that returned real, parseable content
    for cp in links:
        try:
            rtxt = fetch(BASE + cp)
            # a successfully-rendered result page has the finishing-order table
            # ('ran.') or the Race IQ block; if neither, the fetch was a stall/
            # empty capture, not a real 'no hurdles here' page.
            if rtxt and ("ran." in rtxt or "By Horse" in rtxt or "RACEiQ" in rtxt):
                fetched_ok += 1
            header = H.result_header(rtxt)
            cls = H.classify_race_type(header or rtxt)
            if cls["discipline"] != "hurdle":
                continue
            if cls["bucket"] == "other" and not store_other:
                continue
            kept += 1
            meta = H.parse_race_meta(rtxt, path=cp)
            race_id = f"{date}|{cp.split('/')[-2]}|{cp.split('/')[-1]}"
            iq = H.parse_raceiq_jumps_block(rtxt)
            iq_norm = {_norm(k): v for k, v in iq.items()}
            runners = H.extract_runners(rtxt)

            # jurisdiction from the first runner's profile (racecourse href)
            country = None
            if runners and runners[0].get("profile_path"):
                pp0 = runners[0]["profile_path"]
                if pp0 not in profile_cache:
                    profile_cache[pp0] = fetch(BASE + pp0)
                country = H.country_from_profile(profile_cache[pp0])

            races.append({"race_id": race_id, "date": date, "path": cp,
                          "country": country, **cls, **meta,
                          "n_runners_parsed": len(runners),
                          "ran_check": meta.get("field_size") == len(runners)})

            for rn in runners:
                pp = rn.get("profile_path")
                ptxt = ""
                if pp:
                    if pp not in profile_cache:
                        profile_cache[pp] = fetch(BASE + pp)
                    ptxt = profile_cache[pp]
                hdr = H.parse_profile_header(ptxt) if ptxt else {}
                # LEAKAGE-SAFE: store the FULL dated form table RAW. Do NOT
                # pre-compute jumping/career/OR-trajectory here — those summaries
                # baked in look-ahead (they used the horse's history as of crawl
                # day, which for a past race includes future runs). Features are
                # computed at ANALYSIS time by slicing form_rows to date < race
                # date. Records-block career totals are intentionally dropped
                # (today-dated, un-sliceable); career counts are recomputed from
                # the dated form rows instead.
                frows = H.parse_form_rows(ptxt) if ptxt else []   # no limit: full history
                runner_rows.append({
                    "race_id": race_id, "date": date, "country": country,
                    "bucket": cls["bucket"], "grade": cls["grade"],
                    "pos_token": rn["pos_token"], "finish_pos": rn["finish_pos"],
                    "completed": rn["completed"],
                    "weight_lbs": rn.get("weight_lbs"),
                    "weight_vs_top": rn.get("weight_vs_top"),
                    "sp_dec": rn.get("sp_dec"),
                    "horse": rn["horse"], "profile_path": pp,
                    "age": hdr.get("age"), "or_today": hdr.get("or_today"),
                    "form_rows": frows,
                    "raceiq_jumps": iq_norm.get(_norm(rn["horse"] or "")),
                    "rpr_last3": [H.RPR_SENTINEL] * 3,
                    "leakage_safe_schema": True,
                })
            progress(f"  ok {cp.split('/')[-2]} {cp.split('/')[-1]}: {cls['bucket']} "
                     f"({len(runners)}/{meta.get('field_size')} runners, {country})")
        except Exception as e:  # noqa: BLE001
            progress(f"  !! {cp}: {type(e).__name__}: {e}")
            continue

    out = {"date": date, "generated": _dt.datetime.now().isoformat(timespec="seconds"),
           "store_other": store_other, "n_hurdle_races": kept,
           "races": races, "runners": runner_rows}
    # HARDENING (2026-10-25): do NOT write a poisoned empty shard. If discovery
    # FOUND race links for the day (links non-empty) but we parsed ZERO runners,
    # that's a stall/parse failure, not a genuine no-racing day. Writing it would
    # create an empty shard that the resumable 'skip if shard exists' logic then
    # skips forever — the exact bug that silently lost 56 days incl. the entire
    # Cheltenham Festival. Leave the day UN-written so a later pass retries it.
    # A legitimately raceless day (discovery returned no links at all) still
    # writes an empty shard so it isn't retried pointlessly.
    # Treat as a STALL/FETCH FAILURE (do not write, so it retries) only when
    # discovery found race links but NOT ONE of them fetched as a real rendered
    # page. If pages DID render (fetched_ok>0) but none were hurdles, that's a
    # genuine no-hurdle day and we write the empty shard so it isn't retried.
    if links and fetched_ok == 0:
        progress(f"[FAIL] {date}: {len(links)} race links discovered but 0 fetched as rendered "
                 f"pages (stall/empty capture) -> NOT writing shard (will retry next pass).")
        return out
    # extra guard: hurdle races were kept but every one parsed to 0 runners
    # (table-render race condition) — also a failure worth retrying.
    if kept > 0 and len(runner_rows) == 0:
        progress(f"[FAIL] {date}: {kept} hurdle races classified but 0 runners parsed "
                 f"-> NOT writing shard (will retry next pass).")
        return out
    with open(shard, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
    progress(f"[done] {date}: {kept} hurdle races, {len(runner_rows)} runner rows -> {shard}")
    return out


def date_range(start, end):
    s = _dt.date.fromisoformat(start)
    e = _dt.date.fromisoformat(end)
    d = s
    while d <= e:
        yield d.isoformat()
        d += _dt.timedelta(days=1)
