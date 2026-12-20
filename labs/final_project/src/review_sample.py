"""Build the sample of alerts for the analyst review (Meta-AI), including MISSED events.

Each row gets a plain-language explanation: the three values that deviate most from the
normal behavior of the user's PROFILE (statistics from the training days). This is a
description of the event, not an exact decomposition of the Isolation Forest score.
The human columns are left empty on purpose: the review itself is done in M6.
"""

from pathlib import Path

import numpy as np
import pandas as pd

from features import load_events, split_by_day

ROOT = Path(__file__).resolve().parents[1]
SCORES = ROOT / "results" / "if_scores_test.csv"
OUT = ROOT / "review" / "review_sample_isolation_forest.csv"
ALERT_COL = "alert_1.0%"     # main operating point
N_TP, N_FP, N_FN = 10, 10, 10
SEED = 42

NUMERIC = {"hour": "hour", "distance_km": "distance_km", "session_minutes": "session_minutes",
           "bytes_out_mb": "bytes_out_mb", "failed_attempts": "failed_attempts"}
LOG = {"distance_km", "session_minutes", "bytes_out_mb"}
RARE = 0.05


def baselines(train: pd.DataFrame) -> dict:
    base = {}
    for profile, g in train.groupby("profile"):
        stats = {}
        for col in NUMERIC:
            v = np.log1p(g[col]) if col in LOG else g[col].astype(float)
            stats[col] = (v.mean(), max(v.std(), 1e-6))
        base[profile] = {
            "num": stats,
            "protocol": g["protocol"].value_counts(normalize=True).to_dict(),
            "device": g["device"].value_counts(normalize=True).to_dict(),
            "country": g["country"].value_counts(normalize=True).to_dict(),
        }
    return base


def explain(row: pd.Series, base: dict, top: int = 3) -> str:
    b = base[row["profile"]]
    items = []
    for col, (mean, sd) in b["num"].items():
        x = np.log1p(row[col]) if col in LOG else float(row[col])
        z = (x - mean) / sd
        items.append((abs(z), f"{col}={row[col]:g} ({z:+.1f} sd from this profile's normal)"))
    for col in ("protocol", "device", "country"):
        p = b[col].get(row[col], 0.0)
        if p < RARE:
            why = "never seen in this profile's normal events in training" if p == 0 else f"seen in only {p:.0%} of this profile's normal events"
            items.append((6.0 if p == 0 else 3.0, f"{col}={row[col]} ({why})"))
    items.sort(key=lambda t: -t[0])
    return "; ".join(text for _, text in items[:top])


def build() -> pd.DataFrame:
    events = load_events()
    parts = split_by_day(events)
    base = baselines(parts["train"])
    s = pd.read_csv(SCORES)
    d = s.merge(events.drop(columns=["user", "profile", "day", "is_anomaly", "anomaly_type", "difficulty"]),
                on="event_id")
    alert, anomaly = d[ALERT_COL] == 1, d["is_anomaly"] == 1
    d["outcome"] = np.select([alert & anomaly, alert & ~anomaly, ~alert & anomaly],
                             ["true_alert", "false_alert", "missed_attack"], default="true_negative")
    rng = np.random.default_rng(SEED)

    def pick(outcome: str, n: int, strata: list[str]) -> pd.DataFrame:
        pool = d[d["outcome"] == outcome].sample(frac=1.0, random_state=SEED)
        chosen = pool.groupby(strata, group_keys=False).head(1)         # one per group first
        if len(chosen) < n:
            chosen = pd.concat([chosen, pool.drop(chosen.index).head(n - len(chosen))])
        return chosen.head(n)

    sample = pd.concat([
        pick("true_alert", N_TP, ["anomaly_type", "difficulty"]),
        pick("false_alert", N_FP, ["profile"]),
        pick("missed_attack", N_FN, ["anomaly_type", "difficulty"]),
    ])
    sample["model_explanation"] = sample.apply(lambda r: explain(r, base), axis=1)
    for col in ["explanation_reasonable (yes/partly/no)", "could_be_legitimate (yes/no + why)",
                "extra_evidence_needed", "analyst_decision (accept/challenge/escalate)",
                "justification", "attack_mapping (evidence-based or 'none')"]:
        sample[col] = ""
    cols = ["event_id", "outcome", "user", "profile", "day", "hour", "protocol", "device", "country",
            "failed_attempts", "distance_km", "session_minutes", "bytes_out_mb", "score", ALERT_COL,
            "is_anomaly", "anomaly_type", "difficulty", "model_explanation"]
    return sample[cols + [c for c in sample.columns if c not in cols]].sort_values(["outcome", "event_id"])


def main() -> None:
    sample = build()
    OUT.parent.mkdir(exist_ok=True)
    sample.to_csv(OUT, index=False)
    print(sample["outcome"].value_counts().to_string())
    show = sample[["outcome", "profile", "anomaly_type", "difficulty", "score", "model_explanation"]]
    pd.set_option("display.width", 250); pd.set_option("display.max_colwidth", 140)
    print(show.to_string(index=False))


if __name__ == "__main__":
    main()
