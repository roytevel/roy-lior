"""Isolation Forest baseline.

Fitted on the normal training events only. The model's own contamination setting is not
used: alerts come from the shared threshold rule in calibration.py. Hyperparameters are
chosen on the calibration days only (src/tune_isolation_forest.py, results in
results/if_hyperparameter_grid_calibration.csv): every tree sees all training events.
"""

import numpy as np
from sklearn.ensemble import IsolationForest

from calibration import FPR_BUDGETS, alerts, calibrate_threshold
from features import prepare

N_ESTIMATORS = 200


def fit_isolation_forest(X_train: np.ndarray, seed: int = 42) -> IsolationForest:
    return IsolationForest(n_estimators=N_ESTIMATORS, max_samples=len(X_train),
                           random_state=seed).fit(X_train)


def anomaly_score(model: IsolationForest, X: np.ndarray) -> np.ndarray:
    """Higher means more anomalous (the negative of scikit-learn's score_samples)."""
    return -model.score_samples(X)


def run(seed: int = 42) -> dict:
    parts, _pipe, X = prepare()
    model = fit_isolation_forest(X["train"], seed)
    scores = {name: anomaly_score(model, X[name]) for name in X}
    cal_normal = scores["calibration"][parts["calibration"]["is_anomaly"].to_numpy() == 0]
    thresholds = {fpr: calibrate_threshold(cal_normal, fpr) for fpr in FPR_BUDGETS}
    return {"parts": parts, "scores": scores, "thresholds": thresholds, "model": model}


if __name__ == "__main__":
    out = run()
    cal = out["parts"]["calibration"]
    is_normal = cal["is_anomaly"].to_numpy() == 0
    s = out["scores"]["calibration"]
    print(f"train scores: median {np.median(out['scores']['train']):.3f}, 99th pct {np.quantile(out['scores']['train'], .99):.3f}")
    for fpr, thr in out["thresholds"].items():
        a = alerts(s, thr)
        print(f"budget {fpr:.1%}: threshold {thr:.4f} | calibration alerts on normal {a[is_normal].sum()}"
              f"/{is_normal.sum()} ({a[is_normal].mean():.2%}) | alerts on anomalies {a[~is_normal].sum()}/{(~is_normal).sum()}")
