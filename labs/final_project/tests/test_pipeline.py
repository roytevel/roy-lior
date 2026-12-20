"""Tests of the M3 baseline: data generator, split, features, calibration and detector."""

import numpy as np
import pandas as pd
import pytest

import generate_data as gd
from calibration import alerts, calibrate_threshold
from detector_isolation_forest import fit_isolation_forest, run
from features import EXCLUDED, FeaturePipeline, prepare, split_by_day


@pytest.fixture(scope="module")
def df():
    return gd.generate(42)


@pytest.fixture(scope="module")
def prepared(df):
    return prepare(df)


# ---- data generator and labels ------------------------------------------------------------
def test_generator_is_deterministic(df):
    pd.testing.assert_frame_equal(df, gd.generate(42))
    assert not df.equals(gd.generate(7))


def test_counts_and_label_consistency(df):
    assert df["is_anomaly"].sum() == gd.N_ANOMALIES
    assert (df[df.is_anomaly == 1].groupby("anomaly_type").size() == gd.N_ANOMALIES // 4).all()
    assert ((df["is_anomaly"] == 0) == (df["anomaly_type"] == "normal")).all()
    assert ((df["is_anomaly"] == 0) == (df["difficulty"] == "-")).all()
    assert set(df.loc[df.is_anomaly == 1, "difficulty"]) == {"obvious", "subtle"}
    assert 29_000 < (df.is_anomaly == 0).sum() < 31_000


def test_three_profiles_with_expected_users(df):
    assert df.groupby("profile")["user"].nunique().to_dict() == gd.USERS_PER_PROFILE


def test_no_anomalies_in_training_days(df):
    assert df.loc[df.day.isin(gd.TRAIN_DAYS), "is_anomaly"].sum() == 0
    assert df.loc[df.is_anomaly == 1, "day"].between(15, 30).all()


@pytest.mark.parametrize("difficulty,lo,hi", [("obvious", 12, 30), ("subtle", 3.5, 6.0)])
def test_a2_transfer_ranges(df, difficulty, lo, hi):
    a2 = df[(df.anomaly_type == "A2") & (df.difficulty == difficulty)]
    ratio = a2["bytes_out_mb"] / a2["profile"].map({k: v["bytes_median_mb"] for k, v in gd.PROFILES.items()})
    assert ratio.min() >= lo - 0.05 and ratio.max() <= hi + 0.05


def test_a1_obvious_hours_and_subtle_outside_profile_range(df):
    obvious = df[(df.anomaly_type == "A1") & (df.difficulty == "obvious")]
    assert set(obvious["hour"]) <= {0, 1, 2, 3, 4, 23}
    subtle = df[(df.anomaly_type == "A1") & (df.difficulty == "subtle")]
    for profile, g in subtle.groupby("profile"):
        lo, hi = gd.PROFILES[profile]["hour"]["lo"], gd.PROFILES[profile]["hour"]["hi"]
        assert ((g["hour"] < lo) | (g["hour"] > hi)).all()


def test_a4_subtle_only_changes_device(df):
    a4 = df[(df.anomaly_type == "A4") & (df.difficulty == "subtle")]
    own = a4["profile"].map({k: v["device"] for k, v in gd.PROFILES.items()})
    assert (a4["device"] != own).all()
    assert (a4["country"] == "IL").all() and (a4["failed_attempts"] <= 6).all()


# ---- split and features -------------------------------------------------------------------
def test_split_covers_all_days_without_overlap(df):
    parts = split_by_day(df)
    days = [set(p["day"]) for p in parts.values()]
    assert days[0] | days[1] | days[2] == set(range(1, 31))
    assert not (days[0] & days[1]) and not (days[0] & days[2]) and not (days[1] & days[2])
    assert sum(len(p) for p in parts.values()) == len(df)


def test_split_refuses_anomalies_in_training(df):
    bad = df.copy()
    bad.loc[bad.index[0], "is_anomaly"] = 1
    with pytest.raises(ValueError):
        split_by_day(bad)


def test_features_exclude_labels_and_have_no_nan(prepared):
    _parts, pipe, X = prepared
    assert not set(pipe.feature_names_) & set(EXCLUDED)
    assert not any(n.startswith(("is_anomaly", "anomaly_type", "difficulty", "split", "day")) for n in pipe.feature_names_)
    assert all(not np.isnan(m).any() for m in X.values())
    assert X["train"].shape[1] == len(pipe.feature_names_)


def test_scaler_is_fitted_on_training_data_only(prepared):
    parts, pipe, X = prepared
    train_mean = pipe._numeric(parts["train"]).mean(axis=0)
    assert np.allclose(pipe.scaler.mean_, train_mean)
    assert np.allclose(X["train"][:, :6].mean(axis=0), 0, atol=1e-5)
    # transforming other days must not change the fitted statistics
    before = pipe.scaler.mean_.copy()
    pipe.transform(parts["test"])
    assert np.array_equal(before, pipe.scaler.mean_)


def test_unseen_category_becomes_zero_block(prepared):
    parts, pipe, _X = prepared
    row = parts["test"].iloc[[0]].copy()
    row["country"], row["device"] = "RU", "unknown"
    x = pipe.transform(row)[0]
    names = pipe.feature_names_
    assert x[[i for i, n in enumerate(names) if n.startswith("country_")]].sum() == 0
    assert x[[i for i, n in enumerate(names) if n.startswith("device_")]].sum() == 0


# ---- calibration and detector -------------------------------------------------------------
def test_threshold_gives_the_requested_share_of_alerts():
    scores = np.random.default_rng(0).normal(size=20_000)
    thr = calibrate_threshold(scores, 0.01)
    assert alerts(scores, thr).mean() == pytest.approx(0.01, abs=0.001)
    with pytest.raises(ValueError):
        calibrate_threshold(scores, 0.0)


def test_threshold_uses_calibration_normals_only():
    out = run(42)
    cal = out["parts"]["calibration"]
    normal = out["scores"]["calibration"][cal["is_anomaly"].to_numpy() == 0]
    assert out["thresholds"][0.01] == calibrate_threshold(normal, 0.01)
    assert out["thresholds"][0.005] > out["thresholds"][0.01]


def test_detector_is_reproducible_and_seed_dependent(prepared):
    _parts, _pipe, X = prepared
    a = -fit_isolation_forest(X["train"], 1).score_samples(X["test"])
    b = -fit_isolation_forest(X["train"], 1).score_samples(X["test"])
    c = -fit_isolation_forest(X["train"], 2).score_samples(X["test"])
    assert np.allclose(a, b) and not np.allclose(a, c)


def test_normal_alert_rate_on_calibration_matches_budget():
    out = run(42)
    cal = out["parts"]["calibration"]
    normal = cal["is_anomaly"].to_numpy() == 0
    rate = alerts(out["scores"]["calibration"], out["thresholds"][0.01])[normal].mean()
    assert rate == pytest.approx(0.01, abs=0.002)
