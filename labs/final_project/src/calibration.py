"""One threshold rule for every detector (Isolation Forest now, AutoEncoder in M4).

The threshold is the anomaly score that makes the model alert on a fixed share of the
NORMAL events of the calibration days (the false-positive budget). Only calibration data
is used. The test days are never touched here.
"""

import numpy as np

FPR_BUDGETS = (0.01, 0.005)   # main operating point 1%, second point 0.5%


def calibrate_threshold(normal_scores: np.ndarray, fpr: float) -> float:
    """Score above which `fpr` of the normal calibration events would raise an alert."""
    if not 0 < fpr < 1:
        raise ValueError("fpr must be between 0 and 1")
    return float(np.quantile(normal_scores, 1.0 - fpr))


def alerts(scores: np.ndarray, threshold: float) -> np.ndarray:
    """1 where the event raises an alert (a higher score means more anomalous)."""
    return (np.asarray(scores) > threshold).astype(int)
