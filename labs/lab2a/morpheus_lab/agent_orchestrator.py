from __future__ import annotations

import json
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from morpheus_lite.config import load_settings
from morpheus_lite.inference import InferenceRequest, ResilientInference
from morpheus_lite.kafka_io import create_consumer, create_producer, publish
from morpheus_lite.meta_ai import MetaAIAgent
from morpheus_lite.observability import start_metrics, timed
from morpheus_lite.storage import AuditStore


def threat_hunter_agent(alert: dict) -> dict:
    event = alert["source_event"]
    findings: list[str] = []
    if event.get("event_type") in {"privilege_escalation", "suspicious_process"}:
        findings.append("Possible post-compromise activity detected.")
    if event.get("failed_logins", 0) >= 8:
        findings.append("Authentication anomaly suggests brute force or credential stuffing.")
    if event.get("bytes_out", 0) >= 5_000_000:
        findings.append("Possible data exfiltration pattern.")
    if alert.get("fingerprint", {}).get("max_z_score", 0) >= 3:
        findings.append("User behavior deviates significantly from the historical fingerprint.")
    return {
        "agent": "Threat Hunter Agent",
        "findings": findings,
        "mitre_mapping": [
            "TA0006 Credential Access",
            "TA0010 Exfiltration",
            "TA0004 Privilege Escalation",
        ],
    }


def rai_policy_agent(alert: dict, investigation: dict, policies: dict) -> dict:
    risk = float(alert["risk_score"])
    thresholds = policies.get("thresholds", {})
    actions = policies.get("actions", {})
    high = float(thresholds.get("high_risk", 85))
    medium = float(thresholds.get("alert", 60))
    if risk >= high:
        action = actions.get("high_risk", "recommend_isolation_with_human_approval")
        allowed = True
        note = "High risk. Isolation may be recommended, but human approval is required."
    elif risk >= medium:
        action = actions.get("medium_risk", "increase_monitoring")
        allowed = True
        note = "Medium risk. Automated destructive actions are blocked."
    else:
        action = actions.get("low_risk", "no_action")
        allowed = False
        note = "Risk below response threshold."
    return {
        "agent": "RAI Policy Agent",
        "allowed": allowed,
        "recommended_action": action,
        "policy_note": note,
        "human_approval_required": action == "recommend_isolation_with_human_approval",
        "policy_evidence_count": len(alert.get("reasons", [])),
    }


def build_prompt(alert: dict, investigation: dict, rai: dict) -> str:
    return f"""
You are an Explainable AI cybersecurity SOC agent.
Explain the following alert for a SOC analyst.

Alert:
{json.dumps(alert, indent=2)}

Threat Hunter Findings:
{json.dumps(investigation, indent=2)}

Responsible-AI Policy:
{json.dumps(rai, indent=2)}

Include: trigger reason, strongest evidence, MITRE ATT\u0026CK interpretation,
uncertainty, why human approval may be required, and the recommended next step.
"""


def _load_json_file(path: str) -> dict:
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return {}


def compute_system_status(det_util: float, orch_util: float,
                           ingress_bl: float, alert_bl: float) -> str:
    if det_util > 90 or orch_util > 90 or ingress_bl > 500 or alert_bl > 50:
        return "Overloaded"
    if det_util > 70 or orch_util > 70 or ingress_bl > 100 or alert_bl > 10:
        return "High Load"
    return "Normal"


def write_metrics_snapshot(metrics_path: Path, snapshot: dict) -> None:
    Path("data").mkdir(exist_ok=True)
    with open(metrics_path, "a") as f:
        f.write(json.dumps(snapshot) + "\n")


def main() -> None:
    settings = load_settings()
    hl_cfg = settings.raw.get("high_load", {})
    det_capacity = float(hl_cfg.get("detector_capacity_per_sec", 30))
    orch_capacity = float(hl_cfg.get("orchestrator_capacity_per_sec", 5))
    ingress_capacity = int(hl_cfg.get("ingress_capacity", 1000))
    alert_capacity = int(hl_cfg.get("alert_capacity", 100))

    inference_config = settings.raw.get("inference", {})
    # Use deterministic provider in high-load mode for reproducible measurement
    if hl_cfg.get("lab_xai_provider"):
        inference_config = dict(inference_config)
        inference_config["provider"] = hl_cfg["lab_xai_provider"]

    inference = ResilientInference(inference_config)
    meta_agent = MetaAIAgent()
    storage_cfg = settings.raw.get("storage", {})
    audit_store = AuditStore(
        storage_cfg.get("audit_jsonl", "data/audit.jsonl"),
        storage_cfg.get("parquet_directory", "exports"),
    )
    if settings.raw.get("observability", {}).get("enabled", True):
        start_metrics(int(settings.raw.get("observability", {}).get("prometheus_port", 9108)))

    group_id = f"agent-orchestrator-{uuid.uuid4().hex[:8]}"
    consumer = create_consumer(settings, "alerts", group_id)
    producer = create_producer(settings)

    metrics_path = Path(storage_cfg.get("high_load_metrics", "data/high_load_metrics.jsonl"))

    print(f"Agent orchestrator ready on {settings.topic('alerts')} "
          f"[group={group_id}, partitions={settings.topic('alerts')}:0]")

    total_orchestrated = 0
    alert_times: deque[float] = deque(maxlen=50)
    snapshot_seq = 0

    for message in consumer:
        alert = message.value
        orchestrator_start_ts = time.time()
        try:
            with timed("agent_orchestration"):
                investigation = threat_hunter_agent(alert)
                rai = rai_policy_agent(alert, investigation, settings.policies)
                response = inference.predict(
                    InferenceRequest(
                        prompt=build_prompt(alert, investigation, rai),
                        model=inference_config.get("model"),
                        inputs={
                            "risk_score": alert.get("risk_score"),
                            "evidence": alert.get("reasons", []),
                            "recommended_action": rai.get("recommended_action"),
                        },
                    )
                )
                orchestrator_finish_ts = time.time()

                xai = {
                    "agent": f"{response.provider} XAI Agent",
                    "alert_id": alert["alert_id"],
                    "plain_language_explanation": response.output,
                    "evidence": alert.get("reasons", []),
                    "confidence": alert.get("risk_score", 0) / 100,
                    "provider": response.provider,
                    "model": response.model,
                    "latency_ms": round(response.latency_ms, 2),
                    "fallback_used": response.fallback_used,
                    "provider_metadata": response.metadata,
                }
                final_case = {"alert": alert, "investigation": investigation, "rai": rai, "xai": xai}
                meta_ai = meta_agent.review(final_case)
                final_case["meta_ai"] = meta_ai
                final_case["status"] = (
                    "awaiting_human_decision"
                    if rai["human_approval_required"] or not meta_ai["approved"]
                    else "reviewed"
                )

                publish(producer, settings.topic("investigations"), final_case)
                publish(producer, settings.topic("explanations"), xai)
                publish(producer, settings.topic("rai_audit"), rai)
                publish(producer, settings.topic("meta_ai"), meta_ai)
                audit_store.append(final_case)

                total_orchestrated += 1
                alert_times.append(orchestrator_finish_ts)
                print(f"Processed {alert['alert_id']} -> {final_case['status']}")

                # --- Compute high-load metrics snapshot ---
                det_m = alert.get("detector_metrics", {})
                source_event = alert.get("source_event", {})
                generator_ts = float(source_event.get("generator_ts", orchestrator_start_ts))
                det_start_ts = float(det_m.get("detector_start_ts", orchestrator_start_ts))
                det_finish_ts = float(det_m.get("detector_finish_ts", orchestrator_start_ts))

                det_queue_wait_ms = round(det_m.get("queue_wait_ms", 0), 2)
                det_processing_ms = round(det_m.get("processing_ms", 0), 2)
                orch_queue_wait_ms = round((orchestrator_start_ts - det_finish_ts) * 1000, 2)
                orch_processing_ms = round((orchestrator_finish_ts - orchestrator_start_ts) * 1000, 2)
                e2e_latency_ms = round((orchestrator_finish_ts - generator_ts) * 1000, 2)

                # Throughput rates
                if len(alert_times) >= 2:
                    window = alert_times[-1] - alert_times[0] + 0.001
                    orch_rate = len(alert_times) / window
                else:
                    orch_rate = 0.0

                # Read shared stats from other processes
                run_stats = _load_json_file("data/run_stats.json")
                det_stats = _load_json_file("data/detector_stats.json")

                run_id = source_event.get("run_id", run_stats.get("run_id", "unknown"))
                profile = run_stats.get("profile", "unknown")
                gen_rate = run_stats.get("events_per_sec", 0.0)
                total_generated = run_stats.get("total_generated", 0)
                det_rate = det_stats.get("events_per_sec", 0.0)
                total_detected = det_stats.get("total_detected", 0)

                # Utilization estimates
                det_util = min(100.0, (det_rate / det_capacity) * 100) if det_capacity > 0 else 0
                orch_util = min(100.0, (orch_rate / orch_capacity) * 100) if orch_capacity > 0 else 0

                # Backlog estimates (queue wait × throughput)
                ingress_bl = round(max(0.0, det_queue_wait_ms * det_rate / 1000), 1)
                alert_bl = round(max(0.0, orch_queue_wait_ms * orch_rate / 1000), 1)

                system_status = compute_system_status(det_util, orch_util, ingress_bl, alert_bl)
                snapshot_seq += 1

                snapshot = {
                    "run_id": run_id,
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "profile": profile,
                    "snapshot_seq": snapshot_seq,
                    "generator_events_per_sec": round(gen_rate, 2),
                    "detector_events_per_sec": round(det_rate, 2),
                    "orchestrator_alerts_per_sec": round(orch_rate, 2),
                    "detector_utilization_pct": round(det_util, 1),
                    "orchestrator_utilization_pct": round(orch_util, 1),
                    "ingress_backlog_estimate": ingress_bl,
                    "ingress_capacity": ingress_capacity,
                    "alert_backlog_estimate": alert_bl,
                    "alert_capacity": alert_capacity,
                    "detector_queue_wait_ms": det_queue_wait_ms,
                    "detector_processing_ms": det_processing_ms,
                    "orchestrator_queue_wait_ms": orch_queue_wait_ms,
                    "orchestrator_processing_ms": orch_processing_ms,
                    "e2e_latency_ms": e2e_latency_ms,
                    "system_status": system_status,
                    "total_generated": total_generated,
                    "total_detected": total_detected,
                    "total_orchestrated": total_orchestrated,
                }
                write_metrics_snapshot(metrics_path, snapshot)

        except Exception as exc:
            publish(
                producer,
                settings.topic("dead_letter"),
                {"component": "agent_orchestrator", "alert": alert, "error": str(exc)},
            )
            print(f"Failed to process alert: {exc}")


if __name__ == "__main__":
    main()
