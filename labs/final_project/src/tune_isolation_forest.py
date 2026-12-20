"""Choose the Isolation Forest hyperparameters on the CALIBRATION days only.

The criterion is average precision on the calibration events (threshold free). The test
days are not used. The chosen values are then fixed in detector_isolation_forest.py.
"""

import itertools
from pathlib import Path

import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score

from calibration import alerts, calibrate_threshold
from features import prepare

OUT = Path(__file__).resolve().parents[1] / "results" / "if_hyperparameter_grid_calibration.csv"


def main(seed: int = 42) -> pd.DataFrame:
    parts, _pipe, X = prepare()
    y = parts["calibration"]["is_anomaly"].to_numpy()
    rows = []
    for max_samples, max_features in itertools.product([256, 1024, 4096, "train_size"], [1.0, 0.5]):
        n = len(X["train"]) if max_samples == "train_size" else max_samples
        model = IsolationForest(n_estimators=200, max_samples=n, max_features=max_features,
                                random_state=seed).fit(X["train"])
        s = -model.score_samples(X["calibration"])
        a = alerts(s, calibrate_threshold(s[y == 0], 0.01))
        rows.append({"max_samples": max_samples, "max_features": max_features,
                     "average_precision": round(average_precision_score(y, s), 4),
                     "recall_at_1pct_fpr": round(a[y == 1].mean(), 4),
                     "realised_fpr": round(a[y == 0].mean(), 4)})
    grid = pd.DataFrame(rows).sort_values("average_precision", ascending=False)
    OUT.parent.mkdir(exist_ok=True)
    grid.to_csv(OUT, index=False)
    return grid


if __name__ == "__main__":
    print(main().to_string(index=False))
