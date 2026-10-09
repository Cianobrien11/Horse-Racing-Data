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
WEIGHT_PROFILES = {
    'sprint':  {'fsp': 0.20, 'topspd_rank': 0.50, 'stride': 0.15, 'accel': 0.15},
    'mile':    {'fsp': 0.35, 'topspd_rank': 0.35, 'stride': 0.15, 'accel': 0.15},
    'staying': {'fsp': 0.50, 'topspd_rank': 0.22, 'stride': 0.18, 'accel': 0.10},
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
    out = pd.DataFrame({
        'iq_fsp_avg':        g['fsp_pct'].mean()      if 'fsp_pct' in df else np.nan,
        'iq_fsp_rank_avg':   g['fsp_rank'].mean()     if 'fsp_rank' in df else np.nan,
        'iq_topspd_avg':     g['topspd_mph'].mean()   if 'topspd_mph' in df else np.nan,
        'iq_topspd_rank_avg':g['topspd_rank'].mean()  if 'topspd_rank' in df else np.nan,
        'iq_stride_avg':     g['stride_m'].mean()     if 'stride_m' in df else np.nan,
        'iq_accel_avg':      g['accel_s'].mean()      if 'accel_s' in df else np.nan,
        'iq_runs':           g.size(),
    })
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
    # map z-blend to 0-100 within this race via min-max
    b = blended.astype(float)
    rng = (b.max() - b.min()) or 1.0
    f['RaceIQ_Speed'] = ((b - b.min()) / rng * 100).round(1)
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
