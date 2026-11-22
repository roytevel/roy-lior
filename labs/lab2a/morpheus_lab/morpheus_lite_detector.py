from __future__ import annotations

import json
import random
import time
from collections import deque
from pathlib import Path

from sklearn.ensemble import IsolationForest

from morpheus_lite.config import load_settings
from morpheus_lite.fingerprinting import FingerprintStore
from morpheus_lite.kafka_io import create_consumer, create_producer, publish
from morpheus_lite.observability import start_metrics, timed

RISKY_COUNTRIES = {"RU", "CN", "IR", "KP"}
SUSPICIOUS_EVENT_TYPES = {"privilege_escalation", "suspicious_process"}


def extract_features(event: dict) -> list[float]:
    return [
        float(event.get("failed_logins", 0)),
        float(event.get("bytes_out", 0)),
        float(event.get("process_count", 0)),
        1.0 if event.get("country") in RISKY_COUNTRIES else 0.0,
        1.0 if event.get("event_type") in SUSPICIOUS_EVENT_TYPES else 0.0,
    ]


def train_baseline_model() -> IsolationForest:
    normal_samples = [
        [random.randint(0, 3), random.randint(1_000, 500_000), random.randint(20, 120), 0, 0]
        for _ in range(500)
    ]
    model = IsolationForest(n_estimators=100, contamination=0.12, random_state=42)
    model.fit(normal_samples)
    return model


def explain_event(event: dict) -> list[str]:
    reasons: list[str] = []
    if event.get("failed_logins", 0) >= 8:
        reasons.append("high number of failed login attempts")
    if event.get("bytes_out", 0) >= 5_000_000:
        reasons.append("large outbound data transfer")
    if event.get("process_count", 0) >= 150:
        reasons.append("abnormally high process count")
    if event.get("country") in RISKY_COUNTRIES:
        reasons.append("login/source country is outside normal profile")
    if event.get("event_type") in SUSPICIOUS_EVENT_TYPES:
        reasons.append(f"suspicious event type: {event.get('event_type')}")
    return reasons


def score_event(event: dict, model: IsolationForest, fingerprint: dict) -> tuple[int, list[str], float, int, list[float]]:
    features = extract_features(event)
    prediction = int(model.predict([features])[0])
    anomaly_score = float(model.decision_function([features])[0])
    reasons = explain_event(event)
    risk_score = 70 if prediction == -1 else 20
    if prediction == -1:
        reasons.append("Isolation Forest marked this event as anomalous")
    if fingerprint.get("user_specific") and fingerprint.get("max_z_score", 0) >= 3:
        reasons.append(f"user-specific fingerprint deviation z={fingerprint['max_z_score']}")
        risk_score = max(risk_score, 80)
    evidence_count = len([r for r in reasons if not r.startswith("Isolation Forest")])
    risk_score = max(risk_score, {0: 20, 1: 50, 2: 70, 3: 85}.get(evidence_count, 100))
    return min(risk_score, 100), reasons, anomaly_score, prediction, features


def write_detector_stats(run_id: str, profile: str, total: int,
                          rate: float, avg_queue_wait: float, avg_processing: float) -> None:
    Path("data").mkdir(exist_ok=True)
    with open("data/detector_stats.json", "w") as f:
        json.dump({
            "run_id": run_id,
            "profile": profile,
            "total_detected": total,
            "events_per_sec": round(rate, 2),
            "avg_queue_wait_ms": round(avg_queue_wait, 2),
            "avg_processing_ms": round(avg_processing, 2),
            "ts": time.time(),
        }, f)


def main() -> None:
    settings = load_settings()
    storage = settings.raw.get("storage", {})
    fingerprint_store = FingerprintStore(storage.get("fingerprint_state", "data/fingerprint_profiles.json"))
    model = train_baseline_model()
    if settings.raw.get("observability", {}).get("enabled", True):
        start_metrics(int(settings.raw.get("observability", {}).get("prometheus_port", 9108)) + 1)
    consumer = create_consumer(settings, "raw_events", "morpheus-lite-detector-ml")
    producer = create_producer(settings)
    print("Isolation Forest and user fingerprinting initialized")

    total_detected = 0
    event_times: deque[float] = deque(maxlen=50)
    queue_waits: deque[float] = deque(maxlen=50)
    processing_times: deque[float] = deque(maxlen=50)
    last_stats_write = time.time()
    current_run_id = "unknown"
    current_profile = "unknown"

    for message in consumer:
        event = message.value
        detector_start_ts = time.time()
        try:
            with timed("detector"):
                fingerprint = fingerprint_store.score(event)
                score, reasons, anomaly_score, prediction, features = score_event(event, model, fingerprint)
                trusted_normal = score < 60 and event.get("label") != "suspicious"
                fingerprint_store.update(event, trusted_normal=trusted_normal)

                detector_finish_ts = time.time()
                processing_ms = round((detector_finish_ts - detector_start_ts) * 1000, 2)
                generator_ts = float(event.get("generator_ts", detector_start_ts))
                queue_wait_ms = round((detector_start_ts - generator_ts) * 1000, 2)

                total_detected += 1
                event_times.append(detector_finish_ts)
                queue_waits.append(queue_wait_ms)
                processing_times.append(processing_ms)

                current_run_id = event.get("run_id", "unknown")
                current_profile = "unknown"

                if score >= settings.policies.get("thresholds", {}).get("alert", 60):
                    alert = {
                        "alert_id": f"alert-{message.partition}-{message.offset}",
                        "correlation_id": event.get("correlation_id", f"raw-{message.partition}-{message.offset}"),
                        "source_event": event,
                        "risk_score": score,
                        "detector": "isolation-forest-plus-user-fingerprint",
                        "ml_model": "IsolationForest",
                        "isolation_forest_prediction": prediction,
                        "anomaly_score": anomaly_score,
                        "fingerprint": fingerprint,
                        "features": {
                            "failed_logins": features[0],
                            "bytes_out": features[1],
                            "process_count": features[2],
                            "risky_country": features[3],
                            "suspicious_event_type": features[4],
                        },
                        "reasons": reasons,
                        "status": "new",
                        "detector_metrics": {
                            "detector_start_ts": detector_start_ts,
                            "detector_finish_ts": detector_finish_ts,
                            "queue_wait_ms": queue_wait_ms,
                            "processing_ms": processing_ms,
                        },
                    }
                    publish(producer, settings.topic("alerts"), alert)
                    print("ALERT:", alert["alert_id"], score, reasons)

        except Exception as exc:
            print(f"Detector error: {exc}")

        # Write stats every 10 events or 5 seconds
        now = time.time()
        if total_detected % 10 == 0 or (now - last_stats_write) >= 5.0:
            if len(event_times) >= 2:
                window = event_times[-1] - event_times[0] + 0.001
                rate = len(event_times) / window
            else:
                rate = 0.0
            avg_qw = sum(queue_waits) / len(queue_waits) if queue_waits else 0.0
            avg_pm = sum(processing_times) / len(processing_times) if processing_times else 0.0

            # Read profile from run_stats if available
            try:
                with open("data/run_stats.json") as f:
                    rs = json.load(f)
                    if rs.get("run_id") == current_run_id:
                        current_profile = rs.get("profile", "unknown")
            except Exception:
                pass

            write_detector_stats(current_run_id, current_profile, total_detected, rate, avg_qw, avg_pm)
            last_stats_write = now


if __name__ == "__main__":
    main()
