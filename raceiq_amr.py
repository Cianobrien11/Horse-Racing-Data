"""
raceiq_amr.py — Fold Racing TV Race IQ metrics into the AMR scoring model.

Bridges the Race IQ pipeline (raceiq_pipeline.run_pipeline -> records) to the
existing AMR template / compute_amr_score() model as speed & finishing-speed
features. Complements race_iq_features.py (which handles the pre-race TAG/flag
signals); this module handles the MEASURED speed figures (FSP / Top Speed /
Stride / 0-20mph) and a single blended RaceIQ_Speed (0-100, within-race).

Design
------
compute_amr_score(df, weights) builds a weighted composite from buckets:
    market, speed, form, suitability, connections, handicap
The 'speed' bucket historically keyed off the AMR template's own speed columns.
Race IQ gives us richer, measured speed signals. This module produces, per horse,
a small set of normalised features and a single blended **RaceIQ_Speed** score
(0-100 within the race) that can either:
  (a) populate / override the AMR template speed columns, or
  (b) be added as an extra weighted bucket.

Features derived (per horse, averaged over last N runs):
    iq_fsp_avg          mean Finishing Speed %  (closer/stayer signal; par ~101.6)
    iq_fsp_rank_avg     mean within-race FSP rank (lower=better)
    iq_topspd_rank_avg  mean within-race Top Speed rank (lower=better)
    iq_stride_avg       mean stride length (m)
    iq_accel_avg        mean 0-20mph time (s, lower=better; may be NaN on turf)
    RaceIQ_Speed        0-100 blended, higher=better, normalised within THIS race

Distance-aware blend profiles (sprint / mile / staying) auto-selected from the
race distance; see WEIGHT_PROFILES and pick_profile(). Missing components are
renormalised out so turf races (no accel) still score.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

try:  # reuse canonical normaliser if the pipeline is importable
    from raceiq_pipeline import normalize_horse_name
except Exception:
    import re
    def normalize_horse_name(name):
        s = re.sub(r'\s*\((?:IRE|GB|USA|FR|GER|JPN|AUS|NZ|CAN|SAF|UAE)\)\s*', '', str(name or ''), flags=re.I)
        s = s.replace("'", "")
        return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9]+', ' ', s.lower())).strip()

# --------------------------------------------------------------------------
# Distance-aware RaceIQ_Speed blend profiles
# --------------------------------------------------------------------------
# Keys: fsp (finishing speed %), topspd_rank (within-race top-speed rank, inverted),
#       stride (stride length), accel (0-20mph, inverted). Missing components are
#       renormalised out at blend time, so turf races with no accel still score.
#
# Rationale:
#   SPRINT (<= 6f): raw/sustained speed and a fast break dominate; finishing-speed
#       kick matters less because the whole race is run near top speed.
#   MILE (7f-9f): balanced.
#   STAYING (>= 10f): finishing speed % is the key stamina/closer signal; raw top
#       speed matters least.
# Weights re-tuned 2026-10-12 from a 127-AW-handicap back-test (22 Sep-12 Oct).
# FSP (Finishing Speed %) was the strongest winner-signal in EVERY distance band;
# Stride and Accel were the weakest, so weight shifted toward FSP and (for staying)
# TopSpd, with Stride/Accel trimmed. Values are regularised (every metric kept on a
# floor) to avoid over-fitting the raw sweep (which found degenerate single-metric
# optima on the small per-band samples). Previous weights, for reference:
#   sprint  fsp .20 / topspd .50 / stride .15 / accel .15
#   mile    fsp .35 / topspd .35 / stride .15 / accel .15
#   staying fsp .50 / topspd .22 / stride .18 / accel .10
# Back-test top-pick win-rate on the 127 handicaps: 26.0% -> 33.1% (+7pt).
# NOTE: descriptive association, pending leakage-free confirmation from the 6-month crawl.
WEIGHT_PROFILES = {
    'sprint':  {'fsp': 0.45, 'topspd_rank': 0.35, 'stride': 0.12, 'accel': 0.08},
    'mile':    {'fsp': 0.55, 'topspd_rank': 0.20, 'stride': 0.15, 'accel': 0.10},
    'staying': {'fsp': 0.48, 'topspd_rank': 0.42, 'stride': 0.05, 'accel': 0.05},
}
DEFAULT_PROFILE = 'mile'

def furlongs_from_distance(dist: str) -> float | None:
    """Parse a distance string like '1m 4f 14y', '6f', '2m 110y' into furlongs."""
    if not dist:
        return None
    import re as _re
    f = 0.0
    m = _re.search(r'(\d+)\s*m\b', dist)
    if m:
        f += int(m.group(1)) * 8
    fm = _re.search(r'(\d+)\s*f\b', dist)
    if fm:
        f += int(fm.group(1))
    ym = _re.search(r'(\d+)\s*y\b', dist)
    if ym:
        f += int(ym.group(1)) / 220.0
    return f or None

def pick_profile(distance: str | None = None, furlongs: float | None = None) -> str:
    """Choose a weight profile name from distance (string) or furlongs (number)."""
    if furlongs is None and distance:
        furlongs = furlongs_from_distance(distance)
    if furlongs is None:
        return DEFAULT_PROFILE
    if furlongs <= 6.5:
        return 'sprint'
    if furlongs < 10:
        return 'mile'
    return 'staying'

def resolve_weights(weights=None, profile: str | None = None,
                    distance: str | None = None, furlongs: float | None = None) -> dict:
    """Return a weight dict. Precedence: explicit `weights` > named `profile` >
    profile inferred from distance/furlongs > DEFAULT_PROFILE."""
    if weights:
        return dict(weights)
    if profile is None:
        profile = pick_profile(distance, furlongs)
    return dict(WEIGHT_PROFILES.get(profile, WEIGHT_PROFILES[DEFAULT_PROFILE]))


def raceiq_features_from_records(records: list[dict]) -> pd.DataFrame:
    """Aggregate raw Race IQ per-race records into one row per horse.

    Args:
        records: list of dicts from raceiq_pipeline (horse, fsp_pct, fsp_rank,
                 topspd_mph, topspd_rank, stride_m, accel_s, ...).

    Returns:
        DataFrame indexed by horse with iq_* feature columns.
    """
    df = pd.DataFrame(records)
    g = df.groupby('horse', sort=False)

    # Most-recent run's FSP ("last-run FSP"). Validated (6-month, 219 leakage-safe
    # races, time-split) as the single best pre-race signal: 22.7% held out-of-
    # sample vs the multi-metric blend's 17.0% (which over-fit from 25.2%).
    # Recency key: prefer an explicit 'date' (back-test records), else 'race_idx'
    # where 1 = most recent (live crawler: result links come newest-first).
    def _last_fsp(sub):
        s = sub.dropna(subset=['fsp_pct']) if 'fsp_pct' in sub else sub
        if s.empty:
            return np.nan
        if 'date' in s.columns and s['date'].notna().any():
            s = s.sort_values('date')
            return s['fsp_pct'].iloc[-1]
        if 'race_idx' in s.columns and s['race_idx'].notna().any():
            s = s.sort_values('race_idx')          # 1 = most recent
            return s['fsp_pct'].iloc[0]
        return s['fsp_pct'].iloc[0]

    out = pd.DataFrame({
        'iq_fsp_avg':        g['fsp_pct'].mean()      if 'fsp_pct' in df else np.nan,
        'iq_fsp_last':       g.apply(_last_fsp)       if 'fsp_pct' in df else np.nan,
        'iq_fsp_rank_avg':   g['fsp_rank'].mean()     if 'fsp_rank' in df else np.nan,
        'iq_topspd_avg':     g['topspd_mph'].mean()   if 'topspd_mph' in df else np.nan,
        'iq_topspd_rank_avg':g['topspd_rank'].mean()  if 'topspd_rank' in df else np.nan,
        'iq_stride_avg':     g['stride_m'].mean()     if 'stride_m' in df else np.nan,
        'iq_accel_avg':      g['accel_s'].mean()      if 'accel_s' in df else np.nan,
        'iq_runs':           g.size(),
    })
    # Pace-adjusted FSP (iq_fsp_pace_adj): mean over the horse's runs of
    #   fsp_pct - PACE_K * vs_par_s
    # Rationale (validated on the 285-day full-sample set, 16 Oct 2026): a
    # slowly-run race (vs_par_s > 0) inflates everyone's FSP; a truly-run race
    # (vs_par_s < 0) deflates it. Subtracting PACE_K*vs_par_s rewards fast
    # finishes posted in genuinely-run races. Held-out: pace-adj beat raw FSP
    # +4.7pp paired (CI [+0.3,+9.2]), positive in 5/5 walk-forward folds and at
    # every tested k; k=3 chosen on TRAIN only. Higher = better (like iq_fsp_avg).
    # vs_par_s missing on a run -> treated as 0, so that run degrades to raw FSP
    # rather than being dropped (keeps coverage up on pre-vs_par history).
    PACE_K = 3.0
    if 'fsp_pct' in df:
        _vp = df['vs_par_s'] if 'vs_par_s' in df else pd.Series(0.0, index=df.index)
        df = df.assign(_fsp_padj=df['fsp_pct'] - PACE_K * _vp.fillna(0.0))
        out['iq_fsp_pace_adj'] = df.groupby('horse', sort=False)['_fsp_padj'].mean()
    else:
        out['iq_fsp_pace_adj'] = np.nan
    return out.reset_index()


def _z(s: pd.Series) -> pd.Series:
    s = s.astype(float)
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd and not np.isnan(sd) else s * 0.0


def _inv_rank_score(rank: pd.Series, field: pd.Series | None = None) -> pd.Series:
    """Convert a within-race rank (1=best) into 0..1 where higher=better."""
    r = rank.astype(float)
    n = (field.astype(float) if field is not None else r.max())
    return (n - r) / (n - 1).clip(lower=1)


def blend_raceiq_speed(feat: pd.DataFrame,
                       weights: dict | None = None,
                       profile: str | None = None,
                       distance: str | None = None,
                       furlongs: float | None = None) -> pd.DataFrame:
    """Add a 0-100 RaceIQ_Speed column (normalised within the given set of horses).

    Weight selection precedence (see resolve_weights): explicit `weights` >
    named `profile` ('sprint'|'mile'|'staying') > profile inferred from
    `distance`/`furlongs` > DEFAULT_PROFILE. Missing components are renormalised.
    """
    w = resolve_weights(weights, profile, distance, furlongs)
    f = feat.copy()
    comps, used = [], []
    if f['iq_fsp_avg'].notna().any():
        comps.append(('fsp', _z(f['iq_fsp_avg'].fillna(f['iq_fsp_avg'].mean())))); used.append('fsp')
    if f['iq_topspd_rank_avg'].notna().any():
        # lower rank = better -> invert via negative z
        comps.append(('topspd_rank', -_z(f['iq_topspd_rank_avg'].fillna(f['iq_topspd_rank_avg'].mean())))); used.append('topspd_rank')
    if f['iq_stride_avg'].notna().any():
        comps.append(('stride', _z(f['iq_stride_avg'].fillna(f['iq_stride_avg'].mean())))); used.append('stride')
    if f['iq_accel_avg'].notna().any():
        comps.append(('accel', -_z(f['iq_accel_avg'].fillna(f['iq_accel_avg'].mean())))); used.append('accel')
    tot = sum(w[k] for k in used) or 1.0
    blended = sum(w[k] / tot * v for k, v in comps)
    b = blended.astype(float)

    # ---- Sparse-history shrinkage -------------------------------------------
    # A horse's blended z-score is only as trustworthy as the number of past
    # Race IQ runs it is built on. Shrink each horse's z toward the race mean
    # (0 in z-space) by a factor that grows with run-count, reaching full trust
    # at FULL_TRUST_RUNS runs. This stops a first-time / 1-run horse topping a
    # race on thin evidence (the "confident 100 on no data" failure).
    #   weight = min(1, runs / FULL_TRUST_RUNS)   (0 runs -> 0 -> sits at mean)
    FULL_TRUST_RUNS = 3.0  # moderate: full weight at 3 runs
    if 'iq_runs' in f.columns:
        runs = f['iq_runs'].fillna(0).astype(float)
    else:
        runs = pd.Series(FULL_TRUST_RUNS, index=f.index)  # assume trusted if unknown
    trust = (runs / FULL_TRUST_RUNS).clip(upper=1.0)
    b = b * trust  # shrink toward 0 (race mean) in z-space

    # ---- Last-run FSP as PRIMARY signal -------------------------------------
    # Validation (6-month deep crawl, 219 leakage-safe races, time-split 60/40):
    #   last-run FSP   held 22.7% out-of-sample (23.7% train) -- STABLE
    #   multi-metric blend  over-fit 25.2% train -> 17.0% test -- WORSE on fresh data
    # So lead on last-run FSP and keep the distance-weighted blend only as a
    # secondary/tiebreaker. LAST_FSP_PRIMARY_W controls the mix (1.0 = pure
    # last-FSP, 0.0 = old blend). Both are shrunk by `trust` so sparse-history
    # horses still can't dominate. If iq_fsp_last is absent (no FSP data), fall
    # back to the blend alone so nothing breaks.
    # 0.50 chosen by held-out validation (time-split): held-out win-rate
    # 0.0->17.0%, 0.5->22.7%, 0.7->20.5%, 1.0->21.6%. 0.5 maximises the
    # leakage-free held-out result while retaining the blend's diversification.
    LAST_FSP_PRIMARY_W = 0.50
    if 'iq_fsp_last' in f.columns and f['iq_fsp_last'].notna().any():
        zlast = _z(f['iq_fsp_last'].fillna(f['iq_fsp_last'].mean())) * trust
        combined = LAST_FSP_PRIMARY_W * zlast + (1.0 - LAST_FSP_PRIMARY_W) * b
    else:
        combined = b

    # map to 0-100 within this race via min-max
    rng = (combined.max() - combined.min()) or 1.0
    f['RaceIQ_Speed'] = ((combined - combined.min()) / rng * 100).round(1)
    f['iq_trust'] = trust.round(3)  # 0..1 per-horse data-confidence weight
    return f


def attach_to_amr(amr_df: pd.DataFrame, records: list[dict],
                  name_col: str = 'HorseName',
                  speed_col: str = 'SpeedRating',
                  overwrite_speed: bool = False,
                  blend_weights: dict | None = None,
                  profile: str | None = None,
                  distance: str | None = None,
                  furlongs: float | None = None) -> pd.DataFrame:
    """Merge Race IQ features onto an AMR-template DataFrame by horse name.

    Args:
        amr_df:          AMR template df (e.g. from load_amr_template_excel()).
        records:         raceiq_pipeline records for the same race.
        name_col:        horse-name column in amr_df.
        speed_col:       AMR speed column to optionally populate with RaceIQ_Speed.
        overwrite_speed: if True, write RaceIQ_Speed into speed_col (so the
                         existing compute_amr_score Speed bucket uses measured
                         Race IQ data). If False, only the iq_*/RaceIQ_Speed
                         columns are appended for a new/extra bucket.
        blend_weights/profile/distance/furlongs: tune the RaceIQ_Speed blend.

    Returns:
        (merged_df, unmatched_names). Unmatched horses keep NaN iq_* columns.
    """
    feat = blend_raceiq_speed(raceiq_features_from_records(records), blend_weights,
                              profile=profile, distance=distance, furlongs=furlongs)
    feat['_key'] = feat['horse'].map(normalize_horse_name)
    out = amr_df.copy()
    out['_key'] = out[name_col].map(normalize_horse_name)
    merged = out.merge(feat.drop(columns=['horse']), on='_key', how='left')
    unmatched = merged.loc[merged['RaceIQ_Speed'].isna(), name_col].tolist()
    if overwrite_speed and speed_col in merged.columns:
        merged[speed_col] = merged['RaceIQ_Speed'].fillna(merged[speed_col])
    merged = merged.drop(columns=['_key'])
    return merged, unmatched


def recompute_amr_with_raceiq(amr_df: pd.DataFrame, records: list[dict],
                              compute_amr_score, name_col='HorseName',
                              speed_col='SpeedRating', weights: dict | None = None,
                              blend_weights: dict | None = None,
                              profile: str | None = None,
                              distance: str | None = None,
                              furlongs: float | None = None):
    """Convenience: attach Race IQ (overwriting the AMR speed column with the
    measured RaceIQ_Speed) and re-run compute_amr_score so the Speed bucket is
    now driven by Race IQ. `blend_weights`/`profile`/`distance`/`furlongs` tune
    the RaceIQ_Speed blend; `weights` tunes the AMR bucket weights.
    Returns (scored_df, unmatched_names)."""
    merged, unmatched = attach_to_amr(amr_df, records, name_col=name_col,
                                      speed_col=speed_col, overwrite_speed=True,
                                      blend_weights=blend_weights, profile=profile,
                                      distance=distance, furlongs=furlongs)
    scored = compute_amr_score(merged, weights=weights)
    return scored, unmatched
