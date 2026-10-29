# RaceIQ Hurdle Backtest — Final Summary (27 Oct 2026)

**Question:** Is there a betting edge in UK + IRE hurdle races using Racing TV + Race IQ data?
**Answer:** **No demonstrable edge at SP.** The formulas pick winners better than random, but not better than the market.

## 1. Data
- 361 days (24 Oct 2025 – 19 Oct 2026), **3,125 hurdle races, 28,324 runners** (ENG + IRE, foreign tracks removed).
- Handicap 1,741 · Graded/Listed 140 (G1 41, G2 47, G3 20, Listed 53) · Other 1,244.
- Race IQ prior-run figures (last 3 runs) for 1st & 2nd: winners 94% covered (5,442 prior runs), runners-up 84% (4,775).
- Gaps: 2026-06-24 not crawled; 8 days (4–7 Jan, 28 Jan, 6 Feb, 11 Jul, 30 Sep; 42 races) return no Race IQ enrichment.
- RPR unavailable; OR scraped is the *current* mark, not race-day mark (see leaks).

## 2. Leaks found and fixed (all earlier "edges" retracted)
1. **Look-ahead** — profiles list future runs → form sliced to date < race date.
2. **Tie-ordering** — ties broke toward the winner because runners are stored in finishing order. Fixed for the pick (random) and, on 27 Oct, for the win-rate ranking too (F29 win rate 51% → 15%).
3. **OR contamination** — scraped OR is post-race; OR formulas (e.g. F05 +77%) are fake. Only a forward test can assess OR.
4. **Foreign tracks** leaked in → filtered.
5. **56 corrupt empty shards** (incl. Cheltenham Festival) → detected, deleted, re-crawled; crawler hardened.

## 3. 54-formula test (Test 7), €10 level stakes at SP, OR formulas excluded
| Group | Races | Best formula | Win % (random) | ROI | ROI recent 40% | Favourite |
|---|---|---|---|---|---|---|
| Handicap ENG | 1,236 | F28 | 16.0% (13.0%) | +0.2% | −5.7% | −9.2% |
| Handicap ENG (best win %) | 1,236 | F17 | 20.4% (13.0%) | −5.7% | +0.1% | |
| Handicap IRE | 406 | F18 | 11.6% (8.1%) | −7.4% | −14.2% | −2.2% |
| Handicap all | 1,644 | F03 | 14.5% (11.8%) | −7.0% | −1.0% | −7.8% |
| Graded ENG | 72 | F49 / F04 | 28–31% (16%) | +63% | −24% / +126% | −14.4% |
| Graded IRE | 56 | F51 | 23% (15%) | +55% | +119% | −17.1% |
| Graded all | 128 | **F26** | 26.6% (15.6%) | +11.7% | +63.7% | −15.6% |

- 26/30 clean formulas beat random in ENG handicaps after Holm correction — they find winners, but the market prices them.
- Graded profits rest on 56–128 races and a few big-priced winners; none survive Holm within ENG or IRE. **F26 is the one lead worth forward-testing.**

## 4. Race IQ: best recent figure, €10 at SP (1,421 races)
- ENG handicaps: best jumping gain wins 20.4% vs 13.1% random, ROI −12.8%; best Top Speed −4.4%.
- IRE handicaps: figures barely beat random; all lose.
- Graded IRE jumping gain +50% / Entry Speed +37% on 44 races — CIs span heavy loss to big profit.

## 5. "What a winner looks like" (prior-run Race IQ, rank in field, 50 = average)
**Handicaps (1,404 races, 35 tracks):** jumping gain is the most consistent winner trait (ENG 58, IRE 56; ENG winners +0.7 lengths vs rest −0.7). Only three tracks survive the multiple-comparison check:
- **Hereford** — Entry Speed (70)
- **Haydock** — Entry Speed (72)
- **Wetherby** — jumping gain (70; +2.3 v −0.9 lengths)
No pattern: Worcester, Perth, Ayr, Punchestown, Wincanton, Clonmel.

**Graded (94 races):** jumping gain dominates — G1/G2 winners 66 (+5.5 v +4.0 lengths), IRE 67. Runners-up only ~53–55, so it separates the winner from the placed horses. Speed figures matter little in G1s.

## 6. Value-betting test (all 30 clean formulas, run_value_test.py --all)
Method: formula scores -> win probabilities, fitted on the earlier 60% of races only; on the later 40%, back every runner with model prob x SP > threshold (1.0 / 1.1 / 1.25 / 1.5), EUR10 at SP. Two versions: formula alone, and formula + SP blended. 720 combinations.
| Group | Test races | Formula alone | Formula + SP | Formulas that predict better than SP |
|---|---|---|---|---|
| Handicap ENG | 494 | 0/120 profitable; best -9.1% | 7/39 profitable, all on 20-34 bets, no CI above 0 | **0/30** |
| Handicap all | 659 | 0/120 profitable; best -23% | 5/36 profitable, no CI above 0 | **0/30** |
| Graded all | 51 | 104/120 "profitable" (best +40.5%) but on ~10 winners, no CI above 0 | 2/20 profitable | **0/30** |
- **Decisive check:** no formula improves on the SP's own prediction of winners on unseen races. When blended with SP, the fit gives the formula a weight of about zero or slightly negative — it adds nothing the market doesn't already know.
- Graded "value" profits come from backing many big-priced horses across only 51 races; a handful of long-shot winners create them. CIs all span a loss.
- **Value betting confirms the verdict: no edge.**

## 7. Verdict and next steps
- No edge at SP from formulas, Race IQ figures or track profiles.
- Forward-test candidates (frozen, pre-declared): **F26 (graded)**, **graded jumping-gain top pick**, **Hereford/Haydock Entry Speed, Wetherby jumping gain**, and OR-based F05 (only testable live).
- Forward test commands: `python hurdle_prospective.py --freeze YYYY-MM-DD`, `--settle YYYY-MM-DD`, `--report`.

## Files
`Hurdle_Test7_Full.xlsx` · `Hurdle_RaceIQ_TrackGoing.xlsx` (Overall, Track x Going, Winner profile, Graded winner profile, 1st-2nd prior IQ) · `HURDLE_BACKTEST_CHECKLIST.md` (log) · `HURDLE_FORMULA_FRAMEWORK.md`.

## 8. Extra tests (run_extra_tests.py, 27 Oct)
- T1 'other' races (1,098 usable: maiden 623, novice 338, juvenile 56...): 0/30 formulas profitable; all 30 beat random (Holm) but best ROI -8% to -12%; favourite -0.6% ENG / -5% IRE. Race IQ best Top Speed ENG +113% = one 300/1 winner (Blowers, Exeter) + one 80/1; without top 2 winners +0.9%. Not an edge.
- T2 laying favourites at SP (5% comm): all favourites +9.3% (CI 4.7 to 13.9), handicap favs +10.8%, recent 40% +16%. BUT this only mirrors the bookmaker overround on favourites (backing favs loses 9-16% at SP) - you cannot lay at bookmaker SP; at Betfair SP the margin largely disappears. Poor-jumper filters add nothing over laying all favourites (fell/UR last 3: +14%, CI spans 0).
- T3 price bands: every band loses at SP; losses grow with price (handicap evens -5%, 20/1-50/1 -31%, 50/1+ -63%) = classic favourite-longshot bias. Least bad: short prices in novice/maiden races (-3% to -8%), favs in 7-10 runner novice/maiden races (0%).
- T4 each-way (estimated terms): all handicap and 'other' picks lose 6-25%; graded F26 +16% / F32 +14% EW driven by win part on 128 races.
- T5 pre-declared filters: none significant after Holm on the recent 40%. C3 (F17 pick dropping in class) +8% full / +32% recent on 85 bets, CI -45 to +142. C5 track rules (in-sample) collapse to -46% on recent races.
- Verdict unchanged: NO edge at bookmaker SP. Forward-test leads: F26 graded, G1/G2 jumping gain, C3 class-droppers; test favourite-laying only with real Betfair SP/lay prices.

## 9. Scorecard (0-100) backtest, UK vs Ireland (27 Oct)
Score = jumping gain 25% + form 25% + completion 15% + Top Speed 15% + ground record 15% + experience 5%; -10 for a big switch to softer ground; +10 for a lone front-runner on prior Entry Speed (bonus chosen on the earlier 60% only). Win chances calibrate well on unseen races (5-10% band: 7.3% predicted, 7.3% actual).

| Group | Races | Top pick in top half | Random | Top pick wins | Fav wins | Top pick ROI | Fav ROI |
|---|---|---|---|---|---|---|---|
| All (recent 40%) | 1,142 | 68.8% | 47.2% | 24.3% | 33.2% | -11.5% | -16.6% |
| UK all | 1,988 | 67.8% | 46.8% | 25.8% | 37.3% | -11.5% | -11.6% |
| UK handicap | 1,221 | 63.0% | 46.8% | 21.6% | 29.2% | -10.2% | -16.3% |
| UK handicap (recent 40%) | 485 | 63.1% | 46.8% | 21.6% | 25.8% | -4.8% | -25.9% |
| UK novice/maiden | 697 | 76.8% | 46.8% | 32.9% | 51.5% | -14.5% | -2.9% |
| UK graded | 70 | 62.9% | 47.1% | 28.6% | 37.1% | -4.4% | -15.5% |
| Ireland all | 867 | 72.1% | 47.7% | 22.1% | 34.3% | -15.6% | -11.6% |
| Ireland handicap | 405 | 63.5% | 48.1% | 14.8% | 23.7% | -21.8% | -13.0% |
| Ireland novice/maiden | 407 | 81.1% | 47.5% | 29.0% | 44.0% | -12.7% | -9.5% |
| Ireland graded | 55 | 69.1% | 46.3% | 25.5% | 40.0% | +8.8% | -17.9% |

- Strong ranking tool: top pick top half ~68-72% vs 47% random; lowest-scored horse top half only 28%. Biggest score gap (10+ pts) -> 72% top half, 28% wins.
- Still no edge at SP; favourite finds more winners. UK handicaps are the only group where the score clearly loses less than the favourite (watch, not proven).
- Ground: proven-on-going horses win 15.8% (26% in novice/maiden); much-softer switchers 7.6-8.3%; adding ground to the score itself changed little.
- Pace (Entry Speed proxy): lone front-runner wins 22.2% vs 11.9% random, ROI -4.2%; +10 bonus improves ROI ~1pt. True hurdle sectionals not available ("NO SECTIONALS AVAILABLE").
- Forward record: scorecard_today.py (freeze before racing) + scorecard_settle.py (settle evening, --report). Files: Hurdle_Scorecards_UK_IRE.xlsx, Hurdle_Scorecard_Backtest.xlsx.

## 10. Price limits on the scorecard top pick (EUR10 at SP, 2,855 races)
| Rule | Bets | Top half | Wins | ROI |
|---|---|---|---|---|
| No limit | 2,855 | 69.1% | 24.6% | -13.0% |
| Skip if over 10/1 | 2,493 | 72.9% | 27.6% | -8.0% |
| Skip if over 8/1 | 2,327 | 74.1% | 29.0% | -7.5% |
| Skip if over 6/1 | 2,090 | 76.2% | 31.1% | -7.1% |
| Skip if over 4/1 | 1,689 | 79.3% | 35.6% | -2.9% |
| Skip if over 3/1 | 1,279 | 82.3% | 40.2% | -3.3% |
| Skip if over 2/1 | 817 | 84.5% | 47.7% | -3.9% |
- Skipping always beats "next horse under the limit" (which is basically backing the favourite, -8% to -10%).
- Ireland turns positive at short prices: skip over 3/1 +6.7% (324 bets), skip over 2/1 +9.7% (208), driven by novice/maiden; every CI includes a loss; nested subsets, ~110 comparisons -> lead only.
- At 2/1 or shorter the top pick loses ~5 pts less than backing every short-priced runner (-3.9% vs -8.9%) - the score adds a little by skipping favourites it doesn't rate.
- Limits applied with final SP; forward test must use morning prices. Table: Hurdle_Scorecards_UK_IRE.xlsx 'Price limits'.

## 11. Deep dive: where the scorecard works, and can the figures be improved? (27 Oct)
Where the top pick finishes top half most (2,855 races; held up on the recent 40%):
| Group | Races | Top half | Random | Wins |
|---|---|---|---|---|
| Maiden hurdles | 613 | 80.4% | 47% | 31% |
| Novice hurdles | 324 | 76.5% | 47% | 35% |
| 2m1f or shorter | 1,081 | 72.3% | 47% | 25% |
| Ireland | 867 | 71.9% | 48% | 22% |
| Handicaps (weakest type) | 1,626 | 63.0% | 47% | 20% |
| 3m+ (weakest trip) | 433 | 63.3% | 47% | 24% |
- Single figures on their own (recent 40%): form 66.9% top half, jumping gain 63.4%, Entry Speed 59.9%, ground 58.8%, Top Speed 58.4%; days off / class drop / completion add ~nothing alone.
- Re-weighting all 15 figures (fitted on earlier 60%): top half 67.3% vs current 68.7%; ROI gain +3.5 pts, range -9 to +17 = noise. Separate weights per race type overfit (-17.7%). Adding SP lifts top half to 75.6% but loses -15.6% (just backs favourites).
- Verdict: current weights are near the ceiling of these figures. Improvement needs more data (chases, second season), race-day OR, morning prices.
- Caveat: the recent 40% is mostly summer jumping; the earlier 60% is the winter season.

## 12. Favourite rules and breakdown (27 Oct, EUR10 at SP)
| Rule | Bets | Top half | Wins | ROI | Recent 40% |
|---|---|---|---|---|---|
| Top pick IS the favourite | 964 | 82.3% | 42.6% | -5.7% | -8.1% |
| Top pick is NOT the favourite | 1,891 | 62.3% | 15.4% | -16.6% | -12.8% |
| Top pick 6/4 or shorter | 567 | 87.1% | 53.8% | -3.9% | -3.9% |
| Top pick = favourite AND 6/4 or shorter | 541 | 86.9% | 55.1% | -2.4% | -0.9% |
| Benchmark: every favourite | 2,855 | 78.8% | 36.3% | -11.9% | -15.2% |
| Benchmark: every favourite 6/4 or shorter | 1,324 | 86.0% | 50.3% | -7.6% | -11.2% |
| Favourite 6/4 or shorter the score does NOT rate top | 783 | 85.3% | 46.9% | -11.4% | -18.8% |
- The score's main value is sorting favourites: agreed short favourites lose ~2%, short favourites it rejects lose 11-19%.
- Breakdown of the fav + 6/4 rule (542 bets): clear AVOIDS - UK handicaps -19.7% (recent -35.8%), 4-6 runners -12.6%, 3m+ -18.7%. Leads only - odds-on +1.4% (92% top half, 65% wins), 10-13 runners +12.7% (101 bets), UK novice/maiden +3.7%, Ireland +5.0%. Going and score gap make little difference. All positive CIs include a loss.
- Narrowed rule for the forward test (chosen AFTER seeing results - judge only on future races, morning prices): top pick = favourite, 6/4 or shorter, not a UK handicap, 7+ runners, under 3 miles.

## 13. Current verdict (27 Oct 2026)
- No proven edge at SP from anything tested. The scorecard is a good ranking/shortlisting tool (69% top half vs 47% random; win chances well calibrated).
- Rules to record on upcoming races: (1) Ireland - skip if top pick over 3/1; (2) all races - skip if top pick over 4/1; (3) narrowed fav + 6/4 rule above; (4) F26 and best jumping gain in graded races; (5) race-day OR.
- Daily routine: morning `python scorecard_today.py`, evening `python scorecard_settle.py <date>`, any time `--report`. Price rules need the morning price saved at freeze (not yet added).
- Sheets: Hurdle_Scorecards_UK_IRE.xlsx - Price limits, Fav 6-4 rule breakdown, Where score works, Single figures, Fitted weights, UK/Ireland scorecards.

## 14. Racing TV sectionals, pace and course bias (29 Oct 2026)
Data: Racing TV SECTIONALS tab crawled for all 2,856 core races (crawl_sectionals.py); 2,820 have furlong-by-furlong splits for every runner (63/64 courses; the miss was Saratoga, removed as foreign). Parser: rtv_sectionals.py. Pace graded vs same course + trip (early-minus-late leader speed), split into thirds.

What wins at each pace (2,782 races; position a third of the way in):
| Pace | Races | Fav wins | Winners prominent | Mid-field | Held up |
|---|---|---|---|---|---|
| Quick early | 929 | 35.4% | 48% | 33% | 19% |
| Even | 925 | 39.1% | 52% | 30% | 18% |
| Slow, sprint finish | 928 | 42.9% | 56% | 26% | 18% |
- Prominent runners supply ~half of winners at every pace; held-up horses ~18% even when the pace is quick. Stronger on soft/heavy (56-57%), at 2m1f or less (57%); 3m+ is fairest (42% prominent / 25% held up).
- Course bias (Hurdle_Pace_By_Course_Going.xlsx, course_bias.json): strongest front-runner bias Lingfield 85%, Naas 71%, Newbury 71%, Fakenham, Navan, Killarney, Cork; fairest Carlisle 29%, Perth 35%, Wincanton 36%, Cartmel, Exeter. Ground changes it (Wetherby soft 72% vs good 33%; Navan heavy 78%).
- CAUTION: in-race position is only known after the race, so these are descriptive, not a betting rule.

Pre-race tests (earlier 60% vs recent 40%, EUR10 at SP) - none improves on the market:
- Running style from last 3 sectional runs predicts next position only weakly (corr 0.37). Likely leader -22% / -26%; at 2m1f -36% / -44%; at biased courses / soft only "positive" on 69-71 recent bets.
- Finishing speed (late speed, FSP vs race, seconds behind winner, raw FSP): alone 63-64% top half, but blend weight fitted = 0 for all four - adds nothing to the score.
- Pace-hidden form (held up in slow race / prominent in quick race / fast finisher beaten narrowly): no flag beats the all-runners reference in both halves.
- Late speed vs course+going+trip par: fast-vs-par horses win 18-19% vs 12%, but beat the reference by only +1 to +4; "fast finish on a slow day" no value; adding par speed to the score did not help.
- Jumping + speed: lost 2+ lengths jumping but finished fast -> WORSE than price in both halves (-17 / -14 vs reference). Poor jumping persists; supports jumping gain as the strongest signal.
- Note: every runner with a sectional last run beat its same-price baseline by ~+4 (earlier) / ~+10 (recent) - a period quirk; tests are judged against that reference.

Verdict: sectionals give a proper pace grade and course/going bias, but no pre-race input from them improves the score. Model frozen; testing stopped.

Site additions (live after push): course-bias badge on each card, Racing TV Pace and Draw prediction column (hurdles have no draw), going fallback from Timeform, and a recorded-only forward rule rule_bias_prominent (top pick predicted Leader/Prominent at a 55%+ front-runner course).
