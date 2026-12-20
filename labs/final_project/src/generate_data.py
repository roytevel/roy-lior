"""Synthetic insider-threat telemetry with three user profiles and four anomaly types.

One call produces one labelled table (fixed seed). Labels are assigned when an event is
created and are never derived from a model. Anomalies exist only on days 15-30 (the
calibration and test days), so the training days (1-14) contain normal events only.

Usage:  python src/generate_data.py [--seed 42] [--out data/events.csv]
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

N_DAYS = 30
TRAIN_DAYS = range(1, 15)          # 1-14
CALIBRATION_DAYS = range(15, 19)   # 15-18
TEST_DAYS = range(19, 31)          # 19-30
ANOMALY_DAYS = range(15, 31)       # anomalies only here
N_ANOMALIES = 1500                 # 375 per type, about half obvious and half subtle
EVENTS_PER_USER_DAY = 62.5         # about 30,000 normal events over 480 user-days

# user counts per profile
USERS_PER_PROFILE = {"analyst": 8, "developer": 6, "admin": 2}

# Normal behavior of each profile (starting parameters, fixed in M3)
PROFILES = {
    "analyst": {
        "device": "managed_laptop",
        "hour": dict(mean=12.5, sd=2.2, lo=8, hi=17),
        "protocol": {"HTTPS": 0.70, "VPN": 0.28, "SSH": 0.02},
        "session": dict(shape=3.5, scale=10.0),          # mean about 35 min
        "bytes_median_mb": 5.0, "bytes_sigma": 0.5,
        "failed_rate": 0.2,
        "distance": dict(sd=10.0),
    },
    "developer": {
        "device": "developer_workstation",
        "hour": dict(mean=13.5, sd=2.5, lo=9, hi=19),
        "protocol": {"HTTPS": 0.40, "SSH": 0.45, "VPN": 0.15},
        "session": dict(shape=4.0, scale=15.0),          # mean about 60 min
        "bytes_median_mb": 15.0, "bytes_sigma": 0.6,
        "failed_rate": 0.3,
        "distance": dict(sd=15.0),
    },
    "admin": {
        "device": "admin_workstation",
        "hour": dict(mean=13.0, sd=3.5, lo=7, hi=21),
        "protocol": {"SSH": 0.50, "HTTPS": 0.30, "VPN": 0.20},
        "session": dict(shape=3.0, scale=15.0),          # mean about 45 min
        "bytes_median_mb": 10.0, "bytes_sigma": 0.6,
        "failed_rate": 0.2,
        "distance": dict(sd=8.0),
    },
}
PROTOCOLS = ["HTTPS", "VPN", "SSH"]
HOME_COUNTRY = "IL"
OTHER_COUNTRIES = ["RU", "CN", "KP", "IR", "BR"]       # far away: obvious misuse
NEIGHBOR_COUNTRIES = ["CY", "JO", "EG", "GR"]           # close by: subtle misuse
UNKNOWN_DEVICES = ["unknown", "unmanaged_laptop", "mobile"]


def build_users() -> list[tuple[str, str]]:
    users = []
    for profile, n in USERS_PER_PROFILE.items():
        users += [(f"{profile}{i:02d}", profile) for i in range(1, n + 1)]
    return users


def _hour(rng, p) -> int:
    h = p["hour"]
    while True:
        v = int(round(rng.normal(h["mean"], h["sd"])))
        if h["lo"] <= v <= h["hi"]:
            return v


def normal_event(rng, user: str, profile: str, day: int) -> dict:
    p = PROFILES[profile]
    protocols, probs = zip(*p["protocol"].items())
    return {
        "user": user, "profile": profile, "day": day,
        "hour": _hour(rng, p),
        "protocol": str(rng.choice(protocols, p=probs)),
        "device": p["device"],
        "country": HOME_COUNTRY,
        "failed_attempts": int(rng.poisson(p["failed_rate"])),
        "distance_km": float(abs(rng.normal(0, p["distance"]["sd"]))),
        "session_minutes": float(max(1.0, rng.gamma(p["session"]["shape"], p["session"]["scale"]))),
        "bytes_out_mb": float(p["bytes_median_mb"] * rng.lognormal(0, p["bytes_sigma"])),
    }


def make_anomaly(rng, user: str, profile: str, day: int, kind: str, difficulty: str) -> dict:
    """Start from a normal event of the same user, then change only what the type defines."""
    ev = normal_event(rng, user, profile, day)
    p = PROFILES[profile]
    obvious = difficulty == "obvious"

    if kind == "A1":      # off-hours access
        if obvious:       # deep night
            ev["hour"] = int(rng.choice([0, 1, 2, 3, 4, 23]))
        else:             # just outside the profile's working hours
            lo, hi = p["hour"]["lo"], p["hour"]["hi"]
            ev["hour"] = int(rng.choice([lo - 2, lo - 1, hi + 1, hi + 2]))

    elif kind == "A2":    # data staging / large transfer, in normal hours
        factor = rng.uniform(12, 30) if obvious else rng.uniform(3.5, 6.0)
        ev["bytes_out_mb"] = float(p["bytes_median_mb"] * factor)

    elif kind == "A3":    # credential misuse
        if obvious:
            ev["country"] = str(rng.choice(OTHER_COUNTRIES))
            ev["device"] = str(rng.choice(UNKNOWN_DEVICES))
            ev["failed_attempts"] = int(rng.integers(6, 16))
            ev["distance_km"] = float(rng.uniform(800, 9000))
        else:             # exactly one of: new nearby country, unknown device
            if rng.random() < 0.5:
                ev["country"] = str(rng.choice(NEIGHBOR_COUNTRIES))
                ev["distance_km"] = float(rng.uniform(300, 1500))
            else:
                ev["device"] = str(rng.choice(UNKNOWN_DEVICES))
            ev["failed_attempts"] = int(rng.integers(2, 5))

    elif kind == "A4":    # role-inconsistent behavior
        others = [k for k in PROFILES if k != profile]
        other = str(rng.choice(others))
        ev["device"] = PROFILES[other]["device"]
        if obvious:       # another role's device, a protocol rare for this role, and much more data
            rare = [pr for pr, w in p["protocol"].items() if w <= 0.20 and w == min(p["protocol"].values())]
            ev["protocol"] = str(rng.choice(rare or PROTOCOLS))
            ev["bytes_out_mb"] = float(max(PROFILES[other]["bytes_median_mb"], p["bytes_median_mb"]) * rng.uniform(4, 8))
        # subtle: only the device belongs to another role; every other value stays normal
    else:
        raise ValueError(kind)

    ev.update({"is_anomaly": 1, "anomaly_type": kind, "difficulty": difficulty})
    return ev


def generate(seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    users = build_users()
    rows = []
    for day in range(1, N_DAYS + 1):
        for user, profile in users:
            for _ in range(int(rng.poisson(EVENTS_PER_USER_DAY))):
                ev = normal_event(rng, user, profile, day)
                ev.update({"is_anomaly": 0, "anomaly_type": "normal", "difficulty": "-"})
                rows.append(ev)

    per_type = N_ANOMALIES // 4
    days = list(ANOMALY_DAYS)
    for kind in ("A1", "A2", "A3", "A4"):
        for i in range(per_type):
            difficulty = "obvious" if i % 2 == 0 else "subtle"
            user, profile = users[int(rng.integers(len(users)))]
            rows.append(make_anomaly(rng, user, profile, int(rng.choice(days)), kind, difficulty))

    df = pd.DataFrame(rows).sample(frac=1.0, random_state=seed).reset_index(drop=True)
    df = df.sort_values(["day", "hour"], kind="stable").reset_index(drop=True)
    df.insert(0, "event_id", [f"e{i:06d}" for i in range(len(df))])
    df["split"] = np.where(df["day"].isin(TRAIN_DAYS), "train",
                           np.where(df["day"].isin(CALIBRATION_DAYS), "calibration", "test"))
    num = ["distance_km", "session_minutes", "bytes_out_mb"]
    df[num] = df[num].round(2)
    return df


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data" / "events.csv"))
    args = ap.parse_args()
    df = generate(args.seed)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.out, index=False)
    print(f"wrote {len(df)} events to {args.out}")


if __name__ == "__main__":
    main()
