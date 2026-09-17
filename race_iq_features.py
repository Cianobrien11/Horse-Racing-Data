"""
race_iq_features.py — enrich the racing model with Race IQ-style features.

Race IQ (Racing TV / raceiq.com) surfaces pre-race signal tags per runner.
There is no open API, so per-horse values require a Racing TV subscription.
This module defines HOW those signals map to model features and how to
attach them to a races DataFrame, so that when you have the real tag data
the pipeline is ready.

Feature framework (from the Racing TV racecards, Tue 8 Sep 2026):
    sire_sr_going          sire strike-rate on today's going (0-1)
    sire_sr_distance       sire strike-rate at today's distance (0-1)
    sire_sr_course         sire strike-rate at today's course (0-1)
    course_flag            horses-for-courses positive = 1, negative = -1, else 0
    trainer_in_form        trainer in form = 1, out of form = -1, else 0
    trainer_sr_ftob        trainer good SR first time off a break (0-1)
    trainer_sr_hcap_debut  trainer good SR handicap debutants (0-1)
    trainer_sr_ft_headgear trainer good SR first-time headgear (0-1)
    trainer_jockey_uplift  trainer/jockey combo uplift (0-1)
    warning_horse          Race IQ warning flag = 1 (negative signal), else 0
    sectional_eyecatcher   flagged fast sectional last time = 1, else 0
    horse_in_focus         Race IQ "horse in focus" = 1, else 0

Usage with the existing pipeline:
    from race_iq_features import RACE_IQ_FEATURES, attach_race_iq
    df = attach_race_iq(df, tags_dict)          # tags_dict from Racing TV
    model, test_df = train_racing_model(df, feature_cols=BASE + RACE_IQ_FEATURES)
"""

BASE_FEATURES = ["field_size", "recent_form", "days_since_run", "weight",
                 "age", "draw", "jockey_sr", "trainer_sr", "odds"]

RACE_IQ_FEATURES = [
    "sire_sr_going", "sire_sr_distance", "sire_sr_course",
    "course_flag", "trainer_in_form",
    "trainer_sr_ftob", "trainer_sr_hcap_debut", "trainer_sr_ft_headgear",
    "trainer_jockey_uplift", "warning_horse",
    "sectional_eyecatcher", "horse_in_focus",
]

# Mapping from Racing TV tag names -> our feature encoding
TAG_TO_FEATURE = {
    "Sire good strike rate: going":            ("sire_sr_going", "rate"),
    "Sire good strike rate: distance":         ("sire_sr_distance", "rate"),
    "Sire good strike rate: course":           ("sire_sr_course", "rate"),
    "Horses for courses (positive)":           ("course_flag", +1),
    "Horses for courses (negative)":           ("course_flag", -1),
    "Trainer in form":                         ("trainer_in_form", +1),
    "Trainer out of form":                     ("trainer_in_form", -1),
    "Trainer good strike rate: first time off a break": ("trainer_sr_ftob", 1),
    "Trainer good strike rate: handicap debutants":     ("trainer_sr_hcap_debut", 1),
    "Trainer good strike rate: first time headgear":    ("trainer_sr_ft_headgear", 1),
    "Trainer/Jockey uplift":                   ("trainer_jockey_uplift", 1),
    "Warning horse":                           ("warning_horse", 1),
    "Sectional timing eyecatcher":             ("sectional_eyecatcher", 1),
    "Horse in focus":                          ("horse_in_focus", 1),
}


def attach_race_iq(df, tags_by_horse):
    """Attach Race IQ features to a races DataFrame.

    Args:
        df: DataFrame with a 'horse' column (one row per runner).
        tags_by_horse: dict[horse_name] -> list of Racing TV tag strings
            (and optionally {'sire_sr_going': 0.21, ...} numeric overrides).

    Returns:
        df with RACE_IQ_FEATURES columns added (0 / ±1 / rate values).
    """
    for feat in RACE_IQ_FEATURES:
        if feat not in df.columns:
            df[feat] = 0.0

    for i, row in df.iterrows():
        horse = row.get("horse")
        tags = tags_by_horse.get(horse, []) if horse else []
        for tag in tags:
            if isinstance(tags, dict):
                break
            if tag in TAG_TO_FEATURE:
                feat, val = TAG_TO_FEATURE[tag]
                # "rate" means the numeric SR should be supplied separately;
                # a bare tag just flags presence -> use 1.0 as a strong prior.
                df.at[i, feat] = 1.0 if val == "rate" else val
        # numeric overrides (real strike-rate percentages) win if provided
        if isinstance(tags, dict):
            for feat, v in tags.items():
                if feat in RACE_IQ_FEATURES:
                    df.at[i, feat] = v
    return df


ALL_FEATURES = BASE_FEATURES + RACE_IQ_FEATURES
