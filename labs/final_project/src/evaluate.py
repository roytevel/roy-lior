"""Evaluate a detector on the test days (days 19-30). Works for any model that gives scores.

The thresholds come from calibration.py and were fixed on the calibration days. The test
days are scored here once and nothing is changed afterwards.
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, confusion_matrix, roc_auc_score

from calibration import alerts

RESULTS = Path(__file__).resolve().parents[1] / "results"
TEST_DAYS = 12


def summary_row(model: str, budget: float, y: np.ndarray, a: np.ndarray, scores: np.ndarray) -> dict:
    tn, fp, fn, tp = confusion_matrix(y, a, labels=[0, 1]).ravel()
    precision = tp / (tp + fp) if tp + fp else float("nan")
    recall = tp / (tp + fn)
    f1 = 2 * precision * recall / (precision + recall) if tp else 0.0
    return {
        "model": model, "fpr_budget": budget, "tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn),
        "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4),
        "false_alerts_per_1000_normal": round(1000 * fp / (fp + tn), 2),
        "false_alerts_per_day": round(fp / TEST_DAYS, 2),
        "average_precision": round(average_precision_score(y, scores), 4),
        "roc_auc": round(roc_auc_score(y, scores), 4),
    }


def recall_table(test: pd.DataFrame, a: np.ndarray, by: list[str]) -> pd.DataFrame:
    d = test.assign(alert=a)
    d = d[d["is_anomaly"] == 1]
    return (d.groupby(by).agg(anomalies=("alert", "size"), detected=("alert", "sum"), recall=("alert", "mean"))
            .round(4).reset_index())


def evaluate(model: str, test: pd.DataFrame, scores: np.ndarray, thresholds: dict[float, float]):
    y = test["is_anomaly"].to_numpy()
    summary, by_type, by_profile = [], [], []
    for budget, thr in thresholds.items():
        a = alerts(scores, thr)
        summary.append(summary_row(model, budget, y, a, scores))
        t = recall_table(test, a, ["anomaly_type", "difficulty"]); t.insert(0, "fpr_budget", budget); by_type.append(t)
        p = recall_table(test, a, ["profile"]); p.insert(0, "fpr_budget", budget); by_profile.append(p)
    return pd.DataFrame(summary), pd.concat(by_type), pd.concat(by_profile)


def plot_recall(by_type: pd.DataFrame, model: str, budget: float, path: Path) -> None:
    t = by_type[by_type["fpr_budget"] == budget]
    types = sorted(t["anomaly_type"].unique())
    x = np.arange(len(types)); w = 0.38
    fig, ax = plt.subplots(figsize=(7, 4))
    for i, diff in enumerate(["obvious", "subtle"]):
        vals = [float(t[(t.anomaly_type == k) & (t.difficulty == diff)]["recall"].iloc[0]) for k in types]
        bars = ax.bar(x + (i - 0.5) * w, vals, w, label=diff)
        ax.bar_label(bars, fmt="%.2f", fontsize=8)
    ax.set_xticks(x, types); ax.set_ylim(0, 1.1); ax.set_ylabel("Recall on test days")
    ax.set_title(f"{model}: recall by anomaly type (false-alert budget {budget:.1%})")
    ax.legend(); fig.tight_layout(); fig.savefig(path, dpi=150); plt.close(fig)


def main() -> None:
    from detector_isolation_forest import run
    out = run(42)
    test = out["parts"]["test"].reset_index(drop=True)
    scores = out["scores"]["test"]
    summary, by_type, by_profile = evaluate("Isolation Forest", test, scores, out["thresholds"])
    RESULTS.mkdir(exist_ok=True)
    summary.to_csv(RESULTS / "if_summary_test.csv", index=False)
    by_type.to_csv(RESULTS / "if_recall_by_type_test.csv", index=False)
    by_profile.to_csv(RESULTS / "if_recall_by_profile_test.csv", index=False)
    plot_recall(by_type, "Isolation Forest", 0.01, RESULTS / "if_recall_by_type_test.png")
    per_event = test[["event_id", "user", "profile", "day", "is_anomaly", "anomaly_type", "difficulty"]].assign(score=scores)
    for budget, thr in out["thresholds"].items():
        per_event[f"alert_{budget:.1%}"] = alerts(scores, thr)
    per_event.to_csv(RESULTS / "if_scores_test.csv", index=False)
    print("thresholds:", {k: round(v, 4) for k, v in out["thresholds"].items()})
    print(summary.to_string(index=False))
    print(by_type.to_string(index=False))
    print(by_profile.to_string(index=False))


if __name__ == "__main__":
    main()
