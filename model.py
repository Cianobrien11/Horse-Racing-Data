"""
model.py — the prediction engine for the Flask app.

Self-contained: gradient boosting from scratch (NumPy only) so the app runs
anywhere. Generates synthetic races for the demo; swap `get_todays_races()`
for a real data feed (see racing_api_guide.md) to go live.

For a real project, replace the GradBoost class with XGBoost/LightGBM — the
rest of this file stays identical.

FEATURES now include Race IQ-style signals (Racing TV racecard tags). In the
demo they are simulated; in production populate them from Racing TV per-horse
tags — see race_iq_features.py for the tag->feature mapping.
"""

import numpy as np
import pandas as pd


# ==============================================================================
# SYNTHETIC DATA (demo). Replace with a real feed for production.
# ==============================================================================
def generate_data(n_races=2000, seed=42):
    rng = np.random.default_rng(seed)
    rows = []
    for race_id in range(n_races):
        field_size = int(rng.integers(5, 13))
        abilities = rng.normal(0, 1, field_size)
        for i in range(field_size):
            a = abilities[i]
            rows.append(dict(
                race_id=race_id, field_size=field_size, ability=a,
                recent_form=-a + rng.normal(0, 1.2),
                days_since_run=int(rng.integers(7, 120)),
                weight=130 + rng.normal(0, 6) - a * 2,
                age=int(rng.integers(3, 10)),
                draw=int(rng.integers(1, field_size + 1)),
                jockey_sr=float(np.clip(0.12 + a*0.03 + rng.normal(0, 0.05), 0.01, 0.35)),
                trainer_sr=float(np.clip(0.14 + a*0.025 + rng.normal(0, 0.05), 0.01, 0.35)),
                market_signal=a + rng.normal(0, 0.8),
                # ---- Race IQ-style features (Racing TV signal tags) ----------
                # Simulated here as noisy signals of ability so the demo trains.
                # In production, populate from Racing TV per-horse tags via
                # race_iq_features.attach_race_iq(). See race_iq_features.py.
                sire_sr_going=float(np.clip(0.13 + a*0.02 + rng.normal(0, 0.05), 0.01, 0.4)),
                sire_sr_distance=float(np.clip(0.13 + a*0.02 + rng.normal(0, 0.05), 0.01, 0.4)),
                course_flag=int(rng.random() < np.clip(0.12 + a*0.05, 0.02, 0.4)),
                trainer_in_form=int(rng.random() < np.clip(0.25 + a*0.06, 0.05, 0.6)),
                warning_horse=int(rng.random() < np.clip(0.15 - a*0.05, 0.02, 0.4)),
                sectional_eyecatcher=int(rng.random() < np.clip(0.12 + a*0.04, 0.02, 0.35)),
                # Race IQ measured speed (0-100, within-race). Simulated as a
                # noisy ability signal centred ~50 so the model learns a weight;
                # in production populated from data_feed.attach_raceiq().
                raceiq_speed=float(np.clip(50 + a*18 + rng.normal(0, 12), 0, 100)),
            ))
    df = pd.DataFrame(rows)
    df["performance"] = df["ability"] + rng.normal(0, 1.0, len(df))
    df["won"] = 0
    df.loc[df.groupby("race_id")["performance"].idxmax(), "won"] = 1
    exp_sig = np.exp(df["market_signal"])
    race_sum = df.groupby("race_id")["market_signal"].transform(lambda x: np.exp(x).sum())
    df["market_prob"] = np.clip(exp_sig / race_sum, 0.01, 0.99)
    df["odds"] = np.round(1 / df["market_prob"] * 0.83, 2)
    return df


# ==============================================================================
# GRADIENT BOOSTING (from scratch, NumPy only)
# ==============================================================================
def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-np.clip(x, -35, 35)))


class _Node:
    __slots__ = ("feat", "thresh", "left", "right", "value")
    def __init__(self):
        self.feat = self.thresh = self.left = self.right = self.value = None


def _fit_tree(X, g, h, depth, max_depth, min_leaf, lam):
    node = _Node()
    node.value = -g.sum() / (h.sum() + lam)
    if depth >= max_depth or len(g) < 2 * min_leaf:
        return node
    best_gain, best = 0.0, None
    G, H = g.sum(), h.sum()
    for f in range(X.shape[1]):
        col = X[:, f]
        order = np.argsort(col)
        cs = col[order]
        gl = np.cumsum(g[order]); hl = np.cumsum(h[order])
        for i in range(min_leaf - 1, len(cs) - min_leaf):
            if cs[i] == cs[i + 1]:
                continue
            GL, HL = gl[i], hl[i]
            GR, HR = G - GL, H - HL
            gain = GL*GL/(HL+lam) + GR*GR/(HR+lam) - G*G/(H+lam)
            if gain > best_gain:
                best_gain = gain
                best = (f, (cs[i] + cs[i + 1]) / 2)
    if best is None:
        return node
    f, thr = best
    mask = X[:, f] <= thr
    node.feat, node.thresh, node.value = f, thr, None
    node.left = _fit_tree(X[mask], g[mask], h[mask], depth+1, max_depth, min_leaf, lam)
    node.right = _fit_tree(X[~mask], g[~mask], h[~mask], depth+1, max_depth, min_leaf, lam)
    return node


def _pred_tree(node, X):
    if node.value is not None:
        return np.full(len(X), node.value)
    out = np.empty(len(X))
    mask = X[:, node.feat] <= node.thresh
    out[mask] = _pred_tree(node.left, X[mask])
    out[~mask] = _pred_tree(node.right, X[~mask])
    return out


class GradBoost:
    def __init__(self, n_estimators=60, max_depth=3, lr=0.15, min_leaf=30, lam=1.0):
        self.n, self.md, self.lr, self.ml, self.lam = n_estimators, max_depth, lr, min_leaf, lam
        self.trees = []

    def fit(self, X, y):
        X = np.asarray(X, float); y = np.asarray(y, float)
        self.base = np.log(y.mean() / (1 - y.mean()))
        F = np.full(len(y), self.base)
        for _ in range(self.n):
            p = _sigmoid(F)
            g = p - y; h = p * (1 - p)
            tree = _fit_tree(X, g, h, 0, self.md, self.ml, self.lam)
            F += self.lr * _pred_tree(tree, X)
            self.trees.append(tree)
        return self

    def predict_proba(self, X):
        X = np.asarray(X, float)
        F = np.full(len(X), self.base)
        for tree in self.trees:
            F += self.lr * _pred_tree(tree, X)
        return _sigmoid(F)


# Base racing features + Race IQ-style signals (Racing TV racecard tags).
BASE_FEATURES = ["field_size", "recent_form", "days_since_run", "weight",
                 "age", "draw", "jockey_sr", "trainer_sr", "odds"]

RACE_IQ_FEATURES = ["sire_sr_going", "sire_sr_distance", "course_flag",
                    "trainer_in_form", "warning_horse", "sectional_eyecatcher",
                    "raceiq_speed"]

FEATURES = BASE_FEATURES + RACE_IQ_FEATURES

# Neutral default per Race IQ feature when the signal is unavailable for a
# runner. Most tags are 0 (absent); raceiq_speed is a 0-100 scale so its
# neutral midpoint is 50.
RACE_IQ_NEUTRAL = {"raceiq_speed": 50.0}


# ==============================================================================
# MODEL SERVICE — trained once at startup, reused for every request
# ==============================================================================
class PredictionService:
    """Trains the model once, then serves predictions for any race set."""

    def __init__(self):
        self.model = None

    def train(self):
        # Small + few trees so first-request training is fast on tiny free
        # instances (avoids long startup and platform port-bind timeouts).
        df = generate_data(n_races=500, seed=42)
        race_ids = np.sort(df["race_id"].unique())
        cutoff = race_ids[int(len(race_ids) * 0.75)]
        train = df[df["race_id"] <= cutoff]
        self.model = GradBoost(n_estimators=30, max_depth=3, lr=0.2, min_leaf=20).fit(
            train[FEATURES].values, train["won"].values)
        return self

    def predict(self, races_df):
        """Add model_prob (normalised per race) to a races DataFrame.

        races_df must contain all FEATURES columns. For real cards, first call
        race_iq_features.attach_race_iq() to populate the Race IQ columns;
        any missing Race IQ column defaults to 0 (neutral) below.
        """
        races_df = races_df.copy()
        # data_feed.attach_raceiq() writes 'RaceIQ_Speed'; the model feature is
        # 'raceiq_speed'. Map it across if the lowercase feature isn't set.
        if "raceiq_speed" not in races_df.columns and "RaceIQ_Speed" in races_df.columns:
            races_df["raceiq_speed"] = races_df["RaceIQ_Speed"]
        for col in RACE_IQ_FEATURES:
            if col not in races_df.columns:
                races_df[col] = RACE_IQ_NEUTRAL.get(col, 0.0)  # neutral when unavailable
        # fill any per-row gaps with that feature's neutral value too
        for col in RACE_IQ_FEATURES:
            races_df[col] = races_df[col].fillna(RACE_IQ_NEUTRAL.get(col, 0.0))
        races_df["raw"] = self.model.predict_proba(races_df[FEATURES].values)
        races_df["model_prob"] = races_df.groupby("race_id")["raw"].transform(lambda x: x / x.sum())
        return races_df
