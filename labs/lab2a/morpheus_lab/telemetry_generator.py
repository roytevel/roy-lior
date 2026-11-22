from __future__ import annotations

import argparse
import json
import random
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from morpheus_lite.config import load_settings
from morpheus_lite.kafka_io import create_producer, publish

USERS = ["alice", "bob", "charlie", "david", "admin", "svc-backup"]
HOSTS = ["host-01", "host-02", "host-03", "db-01", "web-01", "vpn-gw"]
IPS = ["10.0.0.10", "10.0.0.20", "10.0.0.30", "172.16.1.5", "192.168.1.8"]

PROFILES: dict[str, dict] = {
    "baseline":     {"rate": 1.0,  "attack_prob": 0.12, "burst_on": None, "burst_off": None},
    "normal":       {"rate": 5.0,  "attack_prob": 0.12, "burst_on": None, "burst_off": None},
    "burst":        {"rate": 50.0, "attack_prob": 0.15, "burst_on": 5.0,  "burst_off": 5.0},
    "sustained":    {"rate": 25.0, "attack_prob": 0.15, "burst_on": None, "burst_off": None},
    "attack_surge": {"rate": 25.0, "attack_prob": 0.60, "burst_on": None, "burst_off": None},
}


def make_event(run_id: str, seq: int, attack_prob: float) -> dict:
    is_attack = random.random() < attack_prob
    return {
        "event_id": str(uuid.uuid4()),
        "correlation_id": str(uuid.uuid4()),
        "run_id": run_id,
        "seq": seq,
        "generator_ts": time.time(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user": random.choice(["admin", "svc-backup"] if is_attack else USERS),
        "host": random.choice(HOSTS),
        "src_ip": random.choice(
            ["185.220.101.5", "45.155.205.12", "91.240.118.9"] if is_attack else IPS
        ),
        "event_type": random.choice(
            ["failed_login", "privilege_escalation", "suspicious_process"] if is_attack
            else ["login", "file_access", "dns_query", "http_request"]
        ),
        "failed_logins": random.randint(8, 30) if is_attack else random.randint(0, 3),
        "bytes_out": random.randint(8_000_000, 50_000_000) if is_attack else random.randint(1_000, 500_000),
        "process_count": random.randint(150, 400) if is_attack else random.randint(20, 120),
        "country": random.choice(["RU", "CN", "IR", "KP"] if is_attack else ["IL", "US", "DE", "GB"]),
        "label": "suspicious" if is_attack else "normal",
        "schema_version": "1.0",
    }


def write_run_stats(run_id: str, profile: str, total: int, rate: float) -> None:
    Path("data").mkdir(exist_ok=True)
    with open("data/run_stats.json", "w") as f:
        json.dump({
            "run_id": run_id,
            "profile": profile,
            "total_generated": total,
            "events_per_sec": round(rate, 2),
            "ts": time.time(),
        }, f)


def main() -> None:
    parser = argparse.ArgumentParser(description="Morpheus Lite telemetry generator")
    parser.add_argument("--profile", default="baseline", choices=list(PROFILES))
    parser.add_argument("--events", type=int, default=120)
    args = parser.parse_args()

    cfg = PROFILES[args.profile]
    rate: float = cfg["rate"]
    attack_prob: float = cfg["attack_prob"]
    burst_on: float | None = cfg["burst_on"]
    burst_off: float | None = cfg["burst_off"]

    run_id = str(uuid.uuid4())[:8]
    settings = load_settings()
    producer = create_producer(settings)
    topic = settings.topic("raw_events")

    print(
        f"[Generator] run_id={run_id}  profile={args.profile}  "
        f"target_rate={rate}/s  attack_prob={attack_prob:.0%}  events={args.events}"
    )

    sent = 0
    start_time = time.monotonic()
    burst_phase_start = start_time
    in_burst = True

    while sent < args.events:
        loop_now = time.monotonic()

        if burst_on is not None:
            phase_elapsed = loop_now - burst_phase_start
            if in_burst and phase_elapsed >= burst_on:
                in_burst = False
                burst_phase_start = loop_now
                print(f"  [burst] pause  sent={sent}")
            elif not in_burst and phase_elapsed >= burst_off:
                in_burst = True
                burst_phase_start = loop_now
                print(f"  [burst] on     sent={sent}")

            if not in_burst:
                time.sleep(0.05)
                continue

        event = make_event(run_id, sent, attack_prob)
        publish(producer, topic, event)
        sent += 1

        log_every = max(1, min(100, args.events // 10))
        if sent % log_every == 0 or sent == args.events:
            elapsed = time.monotonic() - start_time
            actual_rate = sent / elapsed if elapsed > 0 else 0
            print(f"  sent={sent}/{args.events}  rate={actual_rate:.1f}/s")
            write_run_stats(run_id, args.profile, sent, actual_rate)

        target_elapsed = sent / rate
        sleep_for = target_elapsed - (time.monotonic() - start_time)
        if sleep_for > 0:
            time.sleep(sleep_for)

    elapsed = time.monotonic() - start_time
    actual_rate = sent / elapsed if elapsed > 0 else 0
    write_run_stats(run_id, args.profile, sent, actual_rate)
    print(f"\n[Generator] Done: {sent} events in {elapsed:.1f}s = {actual_rate:.1f} events/s  run_id={run_id}")


if __name__ == "__main__":
    main()
