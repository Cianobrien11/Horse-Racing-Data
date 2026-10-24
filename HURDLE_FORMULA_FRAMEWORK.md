# Hurdle Formula-Testing Framework (54 formulas + 2 experiments)

Captured verbatim from user spec (2026-10-23). This is the reference for the
formula library (`hurdle_formulas.py`) and evaluation harness (`hurdle_eval.py`).

## Objective
Test multiple theories of how hurdle races are won — separately for HANDICAP,
GRADED (G1/G2/G3) and LISTED hurdles, each further split IRE vs ENG. Find:
- strongest formula for handicap hurdles;
- strongest for graded + Listed;
- formulas that find winners the main model misses;
- formulas that identify VALUE at SP;
- whether combining signals helps, in both IRE and ENG.

## Guardrails (MANDATORY — from validated prior lessons)
- **Multiple-comparison trap**: 54 formulas × 3 race types × 2 jurisdictions ≈ 300+ cells.
  With many tests, some clear a 95% bar by chance. Apply Holm/Bonferroni across the
  family AND walk-forward/time-split validation. Stages 1–3 are HYPOTHESIS GENERATION;
  only a FROZEN held-out period decides. [mem a24e8557a6ef, c6994fbf7e3a]
- **Ranking ≠ betting edge**: report win-rate vs field-adjusted baseline AND ROI@SP.
  Prior related work concluded "no market edge" — temper expectations.
- **Raw vs rank**: within-race features use field-relative ranks (raw absolute figures
  underperformed historically); historical features use fixed pre-race definitions.
- **Leakage-safe**: only information available before the off; today's SP is EVALUATION
  only, never a predictor; today's Race IQ (race just run) is NOT a predictor.
- **Ties broken RANDOMLY** (seeded), never by list order (finishing-order leak).

## Component scores (0–10, higher = better)
- **F (recent form)**: last 5 hurdle starts, weights 40/25/15/12/8 newest-first; each run
  scored by finish position relative to field size + completion. Non-completions penalised
  (F/UR separate from PU). Missing runs ≠ automatic failure.
- **R (rating strength + progression)**: today's OR context + prior OR + rating trend.
  NB handicap: higher OR ≠ automatically better; measure ability RELATIVE to today's mark.
- **J (jumping reliability)**: completion rate + recency-weighted error penalty.
- **U (course/distance/going suitability)**: performance under comparable conditions
  (not merely run counts). ±1f distance band initially; going-group mapping.
- **C (class performance)**: performance vs class of opposition; IRE/ENG class labels NOT
  directly comparable — needs normalization before F38–F40 are valid.
- **T (fitness/development)**: days-since-run, recent improvement, age/development
  (discipline/race-type-specific, not blanket youth preference), experience.
- **E (relevant hurdle experience)**.
- **Market (historical)**: prior-run SP converted to within-race rank / implied prob
  BEFORE combining (never naive across different field sizes).

## Formula library (weights are STARTING hypotheses, tuned on TRAIN only)
F01 Recent form: 60 form / 25 consistency / 15 improvement
F02 Official rating: 50 today OR / 30 prior OR strength / 20 progression
F03 Jumping reliability: 50 completion / 30 recent jumping / 20 experience
F04 Suitability: 35 going / 30 distance / 25 course / 10 related
F05 Handicap efficiency: 40 mark context / 25 mark movement / 20 weight / 15 form
F06 Fitness+progression: 25 recency / 30 improvement / 25 age-dev / 20 experience
F07 Class performance: 40 class-level perf / 30 best prior OR / 20 wins-places / 10 recency
F08 Balanced composite: 25F 20R 15J 15U 10C 10T 5E
F09 Form+jumping: 55 form / 30 jumping / 15 experience
F10 Rating+suitability: 40 rating / 30 suitability / 20 form / 10 jumping
F11 Form+handicap context: 35 form / 25 rating / 20 weight-mark / 10 jumping / 10 suitability
F12 Historical market signal: 60 form-rating composite / 40 prior market
F13 Last-run form: 70 last run / 20 jumping / 10 experience
F14 Three-run form: 50 last3 / 30 consistency / 20 improvement
F15 Five-run trend: 35 form / 30 improvement trend / 20 consistency / 15 jumping
F16 Finishing-strength proxy: 50 finish-rel-field / 30 completion / 20 consistency
F17 Win-focused form: 60 prior win rate / 25 recent form / 15 jumping
F18 Place-focused form: 50 prior place rate / 30 consistency / 20 completion
F19 Form under similar conditions: 50 cond form / 30 general form / 20 jumping
F20 Recency-weighted form: 50 last2 / 30 runs3-4 / 20 runs5-6
F21 Best recent OR: 50 best OR last3 / 30 today OR context / 20 rating trend
F22 OR consistency: 40 avg prior OR / 30 OR consistency / 30 today OR context
F23 Improving mark: 50 rating progression / 30 recent form / 20 jumping
F24 Weight burden: 40 weight-rel-field / 30 rating context / 20 form / 10 reliability
F25 Past winning mark: 50 won-at-comparable-OR / 30 recent form / 20 suitability
F26 Past placing mark: 40 placed-at-comparable-OR / 35 recent form / 25 consistency
F27 Rating×weight interaction: 40 rating / 30 weight / 20 form / 10 improvement
F28 Career completion: 60 career completion / 25 recent reliability / 15 experience
F29 Recent jumping: 60 last5 jumping / 25 last2 / 15 career completion
F30 Error-penalty: 50 recent form / 30 penalty recent F/UR/BD/RO / 20 completion
F31 Experience+reliability: 35 completion / 35 hurdle starts / 30 recent form
F32 Recovery after failure: 50 form-after-noncompletion / 30 subsequent reliability / 20 general
F33 Course specialist: 60 course / 25 general form / 15 jumping
F34 Distance specialist: 60 distance-band / 25 general form / 15 completion
F35 Going specialist: 60 going-group / 25 general form / 15 jumping
F36 Combined conditions: 40 going / 30 distance / 20 course / 10 general
F37 Conditions+recency: 40 recent-comparable-cond / 30 general / 20 jumping / 10 recency
F38 Graded-class experience: 50 prior graded perf / 30 best prior OR / 20 recent form
F39 Class-drop advantage: 40 prior higher-class perf / 35 recent form / 25 rating context
F40 Class-rise resilience: 40 recent form / 30 rating progression / 20 completion / 10 experience
F41 Lightly raced potential: 40 improvement / 30 recent form / 20 age-dev / 10 completion
F42 Proven campaigner: 35 experience / 30 consistency / 20 class perf / 15 completion
F43 Improvement vs OR: 50 improvement prior perf / 30 mark context / 20 consistency
F44 Last-run market signal: 50 prior-run SP rank / 30 recent form / 20 jumping
F45 Avg historical market: 50 avg prior SP rank / 30 recent form / 20 rating context
F46 Market disagreement: 40 form / 30 rating context / 30 historical market
F47 Market+reliability: 40 historical market / 35 jumping / 25 recent form
F48 Big-field handicap: 30 form / 25 rating / 20 jumping / 15 weight / 10 experience
F49 Staying-hurdle: 30 staying-dist form / 25 jumping / 20 going / 15 completion / 10 recency
F50 Sharp-distance: 35 form / 25 jumping / 20 distance / 10 rating / 10 recency
F51 Soft/heavy ground: 40 going perf / 25 jumping / 20 form / 15 completion
F52 Small-field tactical proxy: 40 form / 25 class / 20 jumping / 15 experience (NOT a true pace model — no sectional/run-style data)
F53 Irish handicap specialist: 30 form / 25 mark / 20 jumping / 15 conditions / 10 experience
F54 British handicap specialist: same weights as F53 (test country-specific calibration)

## Race-group test plan
- HANDICAP: F01, F05, F08, F09, F11 first; attention to mark changes/past marks/weight/improvement; split by distance + field size.
- GRADED (G1/2/3): F02, F03, F06, F07, F08, F10; separate novice vs open if sample allows.
- LISTED: F01, F02, F06, F07, F08; test whether handicap form translates; lightly-raced separately.
- Every group split IRE vs ENG; finer splits only with enough races.

## Metrics (report ALL, with sample size + uncertainty)
Winner-in-top-1, top-3, top-5; top-3 finish (place) rate; win/place by predicted rank;
Mean Reciprocal Rank; ROI@SP level-stakes (losing stakes accounted, commission/deductions/
each-way stated); Brier score / log loss (for calibrated probs); Wilson interval (win/place);
bootstrap CI (ROI). Compare vs market benchmark on SAME races + staking. Report diff-vs-baseline
and feature-ablation (remove one group, measure held-out change).

## Stages
1 Baselines F01–F20 → predictive power at all?
2 Specialist F21–F47 → handicap efficiency, suitability, class, market.
3 Race-specific F48–F54 on appropriate subsets vs general on same races.
4 Out-of-sample: freeze best candidates, evaluate on untouched later period, Holm-corrected, with CIs + ROI.

## Experiments
13 Prior-race Race IQ (enrich_prior_raceiq.py): join PREVIOUS race's Race IQ (verified date+horse), test prior jumping/LGJ/speed alongside F08. NEVER the race being predicted. Coverage partial (many jumps tracks omit Race IQ).
14 Probability model: convert scores→win probs calibrated on EARLIER races only; test vs rank selection and market-implied probs. 8/10 ≠ 80% without calibration.

## BUILD STATUS (2026-10-23) — framework built + validated, awaiting full data
- `hurdle_formulas.py`: 20 point-in-time component scores + all 54 formula specs (F01-F54) + GROUP_PLAN.
- `hurdle_eval.py`: harness — within-race rank-normalization, random tie-break, top-1/3/5,
  place rate, MRR, ROI@SP (losing stakes accounted) + bootstrap CI, Wilson CIs, field-adjusted
  baseline, market benchmark (fav@SP), Holm-Bonferroni, time-split, group/jurisdiction splits.
- VALIDATED: all 54 formulas execute cleanly on the crawled-so-far sample (92 handicap races).
  Smoke-test only — NOT results. Early tentative echo of prior work: every formula showed
  NEGATIVE ROI@SP while the market favourite returned +5.5% on the same races (ranking != betting edge).
- READY TO RUN the full Stages 1-4 the moment the 365-day crawl + Race IQ enrichment complete.
- Known build notes: F38-F40 class comparisons need IRE/ENG class normalization (flagged, first-pass
  uses numeric cl); F44-F47 + Exp-13 depend on prior-SP (captured) / prior-Race IQ (enrichment, sparse).
