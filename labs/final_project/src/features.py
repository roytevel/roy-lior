"""Split by day and build the feature matrix shared by both detectors.

Rules that keep the comparison fair:
- The split is by day: train days 1-14 (normal events only), calibration 15-18, test 19-30.
- Every transformation (scaling, encoders) is fitted on the training events only.
- Isolation Forest and the AutoEncoder (M4) use the same matrix from this module.
- Labels and bookkeeping columns are never features.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.preprocessing import OneHotEncoder, StandardScaler

DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "events.csv"

TRAIN_DAYS = range(1, 15)
CALIBRATION_DAYS = range(15, 19)
TEST_DAYS = range(19, 31)

LOG_COLUMNS = ["distance_km", "session_minutes", "bytes_out_mb"]   # right-skewed, so log1p first
COUNT_COLUMNS = ["failed_attempts"]
CATEGORICAL = ["protocol", "device", "country", "profile"]
CYCLIC = "hour"

# never used as input features
EXCLUDED = ["event_id", "user", "day", "split", "is_anomaly", "anomaly_type", "difficulty"]


def load_events(path: Path = DATA_PATH) -> pd.DataFrame:
    return pd.read_csv(path)


def split_by_day(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    parts = {
        "train": df[df["day"].isin(TRAIN_DAYS)].copy(),
        "calibration": df[df["day"].isin(CALIBRATION_DAYS)].copy(),
        "test": df[df["day"].isin(TEST_DAYS)].copy(),
    }
    if parts["train"]["is_anomaly"].any():
        raise ValueError("the training days must contain normal events only")
    return parts


@dataclass
class FeaturePipeline:
    """Fit on the training events, then transform any events with the same rules."""

    def __post_init__(self):
        self.scaler = StandardScaler()
        # An unseen category (for example a country or a device not in the training days)
        # becomes an all-zero block, which no normal event has.
        self.encoder = OneHotEncoder(handle_unknown="ignore", sparse_output=False)
        self.feature_names_: list[str] = []

    def _numeric(self, df: pd.DataFrame) -> np.ndarray:
        cols = [np.log1p(df[c].to_numpy(dtype=float)) for c in LOG_COLUMNS]
        cols += [df[c].to_numpy(dtype=float) for c in COUNT_COLUMNS]
        angle = 2 * np.pi * df[CYCLIC].to_numpy(dtype=float) / 24.0
        cols += [np.sin(angle), np.cos(angle)]
        return np.column_stack(cols)

    @property
    def numeric_names(self) -> list[str]:
        return [f"log1p_{c}" for c in LOG_COLUMNS] + COUNT_COLUMNS + ["hour_sin", "hour_cos"]

    def fit(self, train: pd.DataFrame) -> "FeaturePipeline":
        self.scaler.fit(self._numeric(train))
        self.encoder.fit(train[CATEGORICAL])
        self.feature_names_ = self.numeric_names + list(self.encoder.get_feature_names_out(CATEGORICAL))
        return self

    def transform(self, df: pd.DataFrame) -> np.ndarray:
        numeric = self.scaler.transform(self._numeric(df))
        categorical = self.encoder.transform(df[CATEGORICAL])
        return np.hstack([numeric, categorical]).astype("float32")


def prepare(df: pd.DataFrame | None = None):
    """Return (parts, pipeline, X) where X maps split name to its feature matrix."""
    df = load_events() if df is None else df
    parts = split_by_day(df)
    pipe = FeaturePipeline().fit(parts["train"])
    X = {name: pipe.transform(part) for name, part in parts.items()}
    return parts, pipe, X


if __name__ == "__main__":
    parts, pipe, X = prepare()
    for name, part in parts.items():
        print(f"{name:12s} events={len(part):6d} anomalies={int(part['is_anomaly'].sum()):5d} X={X[name].shape}")
    print("features:", pipe.feature_names_)
