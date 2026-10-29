# RaceIQ Hurdle Backtest — Master Checklist

**Scope:** Hurdle races only (Listed/Graded + Handicap), Ireland + England, separated by jurisdiction.
**Data route:** Racing TV crawl only (no Racing API). OR/FSP proxies for RPR.
**First run:** 90-day validation sample — **21 Jul 2026 → 19 Oct 2026** — across all 4 segments (IRE/ENG × handicap/graded), then extend to 365 days.
**Last updated:** 2026-10-19 (pipeline validated on live test day; Test 1 scaffold built)

## Build status (2026-10-19)
- ✅ Parsers (`raceiq_hurdle_fields.py`) — innerText-first, validated on real result + profile pages.
- ✅ Crawler (`crawl_hurdles.py` + `crawl_hurdles_runner.py`) — standalone Playwright, resumable per-day shards.
- ✅ Live test day 18 Oct: 8 hurdle races, 68 runner rows, field sizes match, handicap OR coverage 100%.
- ✅ Test 1 scaffold (`hurdle_test1.py`) — recent-ability-vs-OR, bucket/country split, Wilson CIs, field-adjusted baseline. Mechanics validated (1 day — not a result; n far too small).
- ⏳ NEXT: run the full 90-day crawl, then Test 1 on the full sample.

## Crawl + Test 1 complete (2026-10-19)
- ✅ 90-day crawl done: **608 hurdle races, 6,070 runner rows** (21 Jul–19 Oct).
  Buckets: handicap 338, other 256, graded **only 14** (summer window — graded
  hurdles cluster in winter; the Listed/Graded MODEL needs the 365-day extension).
  9 genuinely zero-hurdle days (verified: summer flat-only cards, not fetch gaps).
  Handicap OR coverage 83%; field-size integrity 95% (580/608 ran_check=True).
- ✅ Test 1 run on full sample. FINDINGS (honest):
  * OR-best3 / OR-avg3 minus today's OR → top-pick win **6.8%** vs 11.5% baseline
    (CI [4.5,10.2]) = **NEGATIVE edge**. The naive "hidden improver vs mark"
    selector does NOT beat the baseline. Clean pre-race signal; real result.
  * Jump Index (+13.7) and Top Speed (+26.5) look strong BUT are **leakage-suspect**:
    `raceiq_jumps` is captured from the race JUST RUN (today's performance), not a
    prior race — partly outcome, not pre-race input. NOT claimed as an edge until
    the prior-race Race IQ join is built (same class of gap as the OR/SP/vs_par
    capture gaps documented for the AW pipeline).
- ⏳ NEXT: (a) build leakage-safe prior-race Race IQ join so Jump Index/Top Speed
  can be tested pre-race; (b) decide weight capture + re-crawl for Test 2;
  (c) 365-day extension for a viable graded sample.

## Test 2a complete (2026-10-19) — handicap-mark change (weight-independent half)
- Signal: today's OR minus last-run OR, as a within-race top-pick selector; 309 handicap races.
- FALLING mark ("well-handicapped / dropped in weights"): win 7.8% vs 11.6% baseline,
  CI [5.3,11.3] = **NEGATIVE edge**. The classic "well-in" angle does NOT beat baseline.
- RISING mark ("on the up"): win 28.2% vs 11.6%, CI [23.4,33.4] = **+16.6% edge**.
  Direction AGREES with prior KG research (full-sample 'on the up' +4.2pp top-half edge).
  CAVEAT: rising mark ≈ "good recent form", which the market also prices — strong RANKING
  signal, NOT a confirmed betting edge (prior research: win-rate CI touches zero, unconfirmed).
- Test 2b (weight carried / vs top weight / weight change) — BLOCKED on weight capture;
  weight is not in the current shards. Needs crawler upgrade + re-crawl.

## ⚠️ CRITICAL — dataset-wide look-ahead leakage discovered (2026-10-19)
- ROOT CAUSE: profile pages were crawled TODAY (19 Oct), so each horse's FORM table +
  RECORDS block reflect its history UP TO TODAY — including races run AFTER the backtest
  race date. Confirmed: a 21 Jul race's runner shows a form row dated 08 Oct (11 weeks
  in the future relative to that race).
- CONTAMINATED fields (computed from the full-history profile, not point-in-time):
  or_trajectory, jumping (completion_rate / reliability / falls-UR-PU), career_hurdle/chase,
  days_since_run, form_string, recent_form_rows. ALSO today's raceiq_jumps (race just run).
- THEREFORE the Test 1, Test 2a and Test 4 numbers already produced are NOT leakage-safe
  and are RETRACTED as findings (Phase 5 'no future data leaking' is violated).
  CLEAN point-in-time fields: or_today, weight_lbs (now captured), finishing result, SP,
  race meta (date/course/dist/going/class/field/prize), country.
- FIX REQUIRED: reconstruct each runner's pre-race state as of the RACE DATE — i.e. when
  parsing a horse's form/records, use ONLY rows strictly BEFORE the race being scored.
  Options: (a) re-derive all trajectory/jumping/career features from recent_form_rows by
  filtering to date < race_date (recent_form_rows carry dates, so PARTIAL fix possible
  WITHOUT re-crawl — but career totals + OR trajectory need the full pre-race form, only
  4 rows are stored); (b) re-crawl capturing full dated form so point-in-time slices are
  exact. Decision pending.

## Leakage-safe rebuild DONE (2026-10-19) — ready to re-crawl
- DECISION: proper re-crawl with FULL dated form (user-approved).
- `raceiq_hurdle_fields.parse_form_rows` upgraded: now captures per dated row
  date/course/dist/going/cl/type/pos/field/finish/OR (validated, 23 rows on the
  Natural Ability profile fixture). Weight capture (weight_lbs, weight_vs_top)
  added to extract_runners (validated, incl. F/PU non-completers).
- `crawl_hurdles.py` runner rows now store FULL raw `form_rows` + weight; the
  leaky pre-computed fields (jumping/career/or_trajectory/recent_form_rows/
  days_since/form_string) are REMOVED. `leakage_safe_schema: True` stamped.
- NEW `hurdle_features_pit.py`: point-in-time features (jumping, mark-change,
  career, days-since, course/dist/going suitability) computed ONLY from rows
  with date < race_date. PROVEN leak-free: 0 future rows at race dates
  2024-12-01 / 2026-01-01 / 2026-10-18.
- NEXT: user re-crawls 90 days (PC kept awake); then re-run Tests 1/2/3/4
  leakage-safe. Prior-race Race IQ join still deferred (optional, doubles fetches).

## Re-crawl DONE + SECOND leak found & fixed (2026-10-23)
- Leakage-safe re-crawl complete: 608 races, 6070 runner rows, 100% new schema,
  weight 100%, form_rows 85% (rest = debut/novice, a real state).
- ⚠️ SECOND LEAK (tie-ordering): the scoring harness sorted runners by score and
  took the first on ties. Runners are stored in FINISHING ORDER, so ties broke
  toward the best finisher = silent leakage. Jumping-reliability ties averaged
  6 runners/race at the top score (288/316 races had >=3 tied).
  PROOF: jumping-reliability top-pick win  list-order 64.6% -> RANDOM tiebreak 15.8%
  (vs 11.5% baseline). The 64.6% was almost entirely the tie artifact.
- FIX: all scoring must break ties RANDOMLY (seeded) or by a real pre-race key
  (e.g. SP). ALL earlier test numbers used list-order and are RETRACTED.
- First CLEAN leakage-safe + tiebreak-safe signal: jumping reliability (handicap)
  = +4.3% edge, CI [12.2,20.3] vs 11.5% baseline — modest, lower bound barely
  clears baseline. Honest result, not the headline 64%.
- NEXT: re-run Tests 1/2/3/4 with random-tiebreak harness; report with CIs.

## Tests 1-4 + Test 6 CLEAN results (2026-10-23) — leakage-safe + random-tiebreak
- Handicap bucket, baseline ~11.5%, within-race rank-normalized, point-in-time:
  * T2a RISING mark   : win 25.7% edge +14.2% CI[21.2,30.9]  ← ONLY signal clear of baseline
  * T4 jumping reliab : win 15.8% edge +4.3% CI[12.2,20.3]  (marginal)
  * freshness         : +4.0% (marginal) | weight-vs-top heavier: +3.9% (marginal)
  * T3 dist/going suit: +2.1% (CI crosses base) | completion: +1.9% (crosses)
  * T1 recent-OR>today: -6.3% NEGATIVE | mark FALLING: -6.6% NEG | lighter wt: -2.4% NEG
- TEST 6 (pre-declared blend, NOT a bake-off; time-split 60/40, bootstrap CI):
  * rising-mark ALONE: train +18.5% -> held-out TEST +8.6%, boot CI [+1.4,+16.3] — SURVIVES
  * pre-declared BLEND (mark+jump+fresh+wt): train +9.3% -> TEST -1.3%, boot CI [-6.6,+4.5] — COLLAPSES
  * CONCLUSION: combining HURTS. Adding marginal signals diluted the one real signal into
    noise. Best handicap ranking model = rising-mark alone. Do NOT combine.
- STILL OUTSTANDING: rising-mark is a RANKING edge vs field-chance, NOT a proven betting
  edge. Test 8 (ROI vs SP) needs SP capture (currently NOT in schema). Prior KG research on
  related signals concluded 'no market edge' — temper expectations.
- Graded/Listed (Test 7): only 14 races in this window — needs 365-day extension.

## ⚠️ CRITICAL — THIRD/STRUCTURAL leak found in 365-day data (2026-10-24)
- Core-season crawl (190 days, 2,138 races, 18,557 runners, 148 GRADED — Test 7 now viable;
  SP 100%). Ran the 54-formula framework. F05 (handicap efficiency) looked SPECTACULAR:
  held out-of-sample at 32.6% top-1, ROI@SP +76.5% CI[+42,+114], not longshot-driven,
  large sample. TOO good — investigated.
- ROOT CAUSE (confirmed by audit + ablation): a ONE-TIME scrape of profile pages cannot be
  point-in-time for HISTORICAL races. The profile shows the horse AS OF TODAY (Oct 2026):
  * 94% of handicap runners have form rows dated AFTER their race date (future runs present).
    The date-filter strips future FORM ROWS, but...
  * `or_today` (and mark_change/rating features derived from it) is the LATEST scraped OR,
    not the OR on a race day a year ago -> irreducible contamination. mark_change separates
    winners (+7.1 mean) from losers (-1.8) because it partly ENCODES the subsequent career.
  * Out-of-sample test did NOT catch it: BOTH train and test periods are equally contaminated
    (single scrape date), so the leak is uniform, not a train/test gap.
- ABLATION PROOF (F05 on held-out test): full +76.5% ROI -> minus mark_change +22.7% ->
  minus all OR features -28.1% -> pure clean form+jumping -19.5%. The 'edge' WAS the OR leak.
- VERDICT: NO betting edge. Clean prior-only features lose ~20-28% at SP, consistent with the
  market fav's -4.8% and prior 'no market edge' research. F05's result is RETRACTED as a leak.
- IMPLICATION: historical backtesting of RATING-based features from a current scrape is
  INVALID. Only genuinely immutable-at-race-time facts (finishing result, SP, field, distance,
  going, prior FORM-ROW finishes/dates) are safe; today's OR is not. A valid rating backtest
  needs point-in-time OR (the mark on race day), which requires either a historical odds/
  ratings feed or forward-collected data (freeze OR before each race, settle after) — the
  prospective_backtest.py discipline, not a retrospective scrape.

## Test 7 (GRADED/LISTED) + foreign-clean + Excel (2026-10-24)
- Foreign-track leak fixed: FOREIGN_HINTS extended (French/SA/US slugs); removing 228 foreign
  races pulled handicap distance edges down ~+14 -> ~+6 (uncleaned numbers were inflated).
- Clean core-season UK/IRE dataset: 1,910 races, 16,639 runners, 123 graded (G1 34/G2 44/G3 17/Listed 29).
- TEST 7 (clean features, no OR; 111 scored graded races, market fav ROI -7.4%):
  * Best CLEAN signal F52 (form+class+jumping+experience): 32.4% top-1, +16.3 edge; SURVIVES
    time-split (train 34.8% -> held-out 28.9%, edge +13.9).
  * F03 jumping / F42 experience COLLAPSE out-of-sample (30%->18%) — in-sample noise.
  * Grade split: F52 strong in GRADE 1/2 (70 races, 37.1% top-1, +22.2 edge) but weak in
    GRADE 3/LISTED (41 races, +6.3). Real pattern: top-class form ranks well; G3/Listed more open.
  * OR contamination hurts GRADED far less than handicaps (graded ~ not weighted by OR), so
    clean F52 ≈ OR-dependent formulas here. Still a RANKING result, not a betting edge; modest n.
- Deliverables: Hurdle_Backtest_CoreSeason.xlsx (Overview/By Distance/By Track/Races/Runners),
  HURDLE_WHAT_WORKS_WHERE.md. Summer crawl still running (wrapper) toward full year.

## Data-source legend
- ✅ **Available** — validated obtainable from Racing TV result/profile pages (18 Oct 2026 sample).
- 🟡 **Partial** — available but with coverage gaps (e.g. OR blank on non-handicap runs).
- 🔁 **Proxy** — RPR unavailable; substituting OR / Race IQ (Jump Index, Top Speed, FSP-if-present).
- ❌ **Unavailable** — not on Racing TV; needs Racing Post / Pro API.

> **Key finding (validated 18 Oct 2026):** Jumps races publish a DIFFERENT Race IQ metric set than
> AW/flat — **Jump Index (/10), Lengths Gained Jumping (LGJ), Top Speed, Speed Lost, Entry Speed** —
> and frequently have **no FSP** and **no sectionals**. Jump Index + LGJ are the jumping-reliability
> signal the checklist wants, so they replace FSP as the primary Race IQ overlay for hurdles.
> Career hurdle starts/wins/placings come **pre-computed** from the profile "Records" block.

---

## Overall progress — 0 of 47 master tasks complete (0%)

### Phase 1 — Basic race data
- [ ] Race date — ✅ (result URL + header)
- [ ] Racecourse — ✅
- [ ] Race type: handicap / novice / maiden / open — ✅ (race name + classifier)
- [ ] Race grade: Listed / Grade 1 / 2 / 3 — ✅ (`(Grade N)` / `(Listed)` tag)
- [ ] Distance — ✅ (header, e.g. `2m 3f 188y`)
- [ ] Going — ✅ (header; IRE abbrevs `Gd/Sft`, `Heavy`; handles "Good In Places")
- [ ] Field size — ✅ (`(N runners)`)
- [ ] Race class / conditions — ✅ (`(Class N)`)
- [ ] Prize money — ✅ (`Winner: £/€N`; note € for IRE)

### Phase 2 — Horse form and ratings
- [ ] Horse name and age — ✅ (profile header)
- [ ] Official rating (OR) today — ✅ (profile header `Official Rating:`)
- [ ] Official rating on previous runs — 🟡 (Form table OR column; blank on non-hcap/graded)
- [ ] RPR for last 3 runs — 🔁 proxy: OR-last-3 + Jump Index (RPR_unavailable sentinel)
- [ ] Best RPR in last 12 months — 🔁 proxy: best OR / best Top Speed in window
- [ ] Average RPR over last 3 runs — 🔁 proxy: avg OR last 3
- [ ] Finishing positions for last 4 runs — ✅ (Form table POS, `pos/field`)
- [ ] Days since last run — ✅ (profile header `Last Ran:` + Form date diffs)
- [ ] Wins and places at course — 🟡 (derive from Form rows by course)
- [ ] Wins and places at distance — 🟡 (derive from Form rows by distance band)
- [ ] Wins and places on similar going — 🟡 (derive from Form rows by going)
- [ ] Runs and results in today's race grade — 🟡 (derive from Form rows by CL/grade)

### Phase 3 — Hurdle-specific data
- [ ] Number of hurdle starts — ✅ (profile Records block, pre-computed)
- [ ] Hurdle wins and places — ✅ (profile Records block)
- [ ] Falls in last 5 runs — ✅ (Form POS tokens: F)
- [ ] Unseated riders in last 5 runs — ✅ (UR)
- [ ] Pulled-up runs in last 5 runs — ✅ (PU)
- [ ] Recorded jumping errors in last 5 runs — 🟡 (F/UR/RO/REF counted; minor errors not granular)
- [ ] Hurdle completion rate — ✅ (completions / hurdle starts)
- [ ] Jumping reliability score — ✅ (recency-weighted completion + Jump Index overlay)

### Phase 4 — Betting and results
- [ ] Odds available at selection time — ❌/🟡 (no reliable pre-race odds via scrape; SP forecast only)
- [ ] Starting price (SP) — ✅ (Form table SP + result page SP)
- [ ] Bet selection recorded before race — ✅ (freeze step, prospective only)
- [ ] Actual finishing position — ✅ (result page)
- [ ] Win / place result — ✅
- [ ] Stake — ✅ (fixed/level stake assumption, configurable)
- [ ] Gross return — ✅ (from SP + result)
- [ ] Net profit or loss — ✅
- [ ] Betting commission, if applicable — ✅ (config param, exchange only)

### Phase 5 — Backtest validation
- [ ] Handicap and graded races tested separately — ✅ (bucket split)
- [ ] Chronological train/test split — ✅ (date split, reuse prospective_backtest discipline)
- [ ] No future data leaking into predictions — ✅ (strict pre-race freeze)
- [ ] ROI calculated after costs — ✅
- [ ] Win strike rate calculated — ✅ (Wilson CI)
- [ ] Place strike rate calculated — ✅
- [ ] Maximum drawdown calculated — ✅
- [ ] Results split by odds band — ✅ (SP bands)
- [ ] Results tested across multiple seasons — 🟡 (90d sample first; full 365d needed for multi-season)

---

## Test order (do NOT build all formulas at once)
1. **Test 1** — Recent ability vs today's OR → *proxy:* recent OR / Jump Index / Top Speed vs today's OR
2. **Test 2** — Weight carried & handicap-mark changes
3. **Test 3** — Course, distance, going suitability
4. **Test 4** — Jumping errors & completion rate
5. **Test 5** — Pace, running style, race shape (sparse on jumps — Jump Index/LGJ overlay)
6. **Test 6** — Combine strongest variables → handicap hurdle model
7. **Test 7** — Separate Listed/Graded model
8. **Test 8** — Compare both vs SP and realistically-available odds


## Log 27 Oct 2026 — full-year results (3,125 races)
- Race IQ prior enrichment complete: 360/361 days; winners 94% / runners-up 84% covered. 8 days (42 races) no enrichment; 2026-06-24 uncrawled.
- FIX: hurdle_eval.score_race tie leak in winner-rank ordering (stable sort on finishing-order list). Now shuffled before sort; top pick first. F29 win 51% -> 15%.
- Test 7 full year (clean, OR excluded): no profitable handicap formula out of sample (best ENG F28 +0.2% full / -5.7% recent 40%). Graded F26 +11.7% / +63.7% recent (128 races) = lead only. 26/30 formulas beat random in ENG handicaps (Holm) but not the market.
- Race IQ best-figure picks: all handicap groups lose at SP; graded IRE positive on 44 races (CI spans zero).
- Winner profiles: jumping gain = most consistent trait; Hereford/Haydock Entry Speed, Wetherby jumping gain survive multiple-comparison check; graded G1/G2 jumping gain 66.
- Verdict: NO betting edge at SP. Forward-test candidates: F26, graded jumping gain, Hereford/Haydock/Wetherby rules, F05 (live OR).
- Value-betting test: run_value_test.py (calibrate on first 60%, bet p*SP>threshold on last 40%) — results pending.
- Summary: HURDLE_FINAL_SUMMARY.md

- Value-betting test DONE (27 Oct, 720 combos, 30 clean formulas): 0/30 formulas beat SP log-likelihood out of sample in any group; handicap formula-only 0/240 profitable; blend gives formula ~0/negative weight; graded profits (51 test races) longshot noise, all CIs span zero. Verdict unchanged: NO edge.

- Extra tests T1-T5 done 27 Oct - see HURDLE_FINAL_SUMMARY.md section 8. No edge; lay-fav profit = SP overround artefact; needs Betfair prices.

- Scorecard backtest (27 Oct, hurdle_scorecard.py, 2,873 races): top pick finishes top half 68.8% (CI 67-70) vs random 47.1%, held-out 68.3%; favourite 78.6%. Top pick wins 24.0% (fav 38.6/34.0). Win-chance calibration good on test (5-10% band predicted 7.3 actual 7.3). Ground component adds nothing on top (24.0 vs 24.2 without). Softer-ground switch horses win 7.6-8.3%. ROI -13.3% test. Lowest-scored horse top half only 28%. Pace proxy: lone Entry-Speed front-runner wins 22.2% vs 11.9% random, ROI -4.2%.

- 27 Oct: UK/IRE scorecard split + lone-speed +10 bonus done (summary s.9). Forward record scripts: scorecard_today.py (freeze, immutable json) + scorecard_settle.py (settle/report). Racecard parsing untested live.

- 27 Oct: price-limit tests 20/1..2/1 done (summary s.10); best skip-over-4/1 -2.9%; Ireland skip-over-3/1 +6.7% (lead). scorecard_today.py: going now read from racecard text (fallback regex + debug dump).

- 27 Oct: summary sections 11-13 added (deep dive, favourite rules + breakdown, current verdict).

- 29 Oct: sectionals crawl + pace/course-bias/running-style/finishing-speed/par/jumping tests done (summary s.14). No pre-race improvement. MODEL FROZEN - testing stopped; forward test running.
