from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from morpheus_lite.config import load_settings
from morpheus_lite.kafka_io import create_consumer, create_producer, publish
from morpheus_lite.storage import AuditStore
# LAB2A_RESEARCH_V1
from morpheus_lite.research_mode import research_enabled, validate_group, new_session_id, log_event

settings = load_settings()
st.set_page_config(page_title="Morpheus Lite Agentic SOC", layout="wide")
st.title("Morpheus Lite Agentic SOC Dashboard")
st.caption("Kafka -> Detection -> Agent Orchestration -> RAI -> Meta-AI -> Human Decision")

if "cases" not in st.session_state:
    st.session_state.cases = []
if "decisions" not in st.session_state:
    st.session_state.decisions = {}
if "selected_alert_id" not in st.session_state:
    st.session_state.selected_alert_id = None
if "research_session" not in st.session_state:
    st.session_state.research_session = None
if "research_seen" not in st.session_state:
    st.session_state.research_seen = set()

if research_enabled():
    with st.sidebar:
        st.subheader("Research Mode (optional)")
        if st.session_state.research_session is None:
            group_input = st.text_input("Group number (NG-xxx)", key="research_group_input")
            condition = st.selectbox("Research condition", ["standard", "meta_ai_scaffolded"], key="research_condition")
            acknowledged = st.checkbox("I confirm the group has received the research information and has opted in.", key="research_ack")
            if st.button("Start research session", disabled=not acknowledged):
                try:
                    group_id = validate_group(group_input)
                    session_id = new_session_id()
                    st.session_state.research_session = {
                        "group_id": group_id, "session_id": session_id,
                        "condition": condition, "started": time.monotonic(),
                    }
                    log_event(group_id=group_id, session_id=session_id, condition=condition, event_type="session_started")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
        else:
            rs = st.session_state.research_session
            st.caption(f"Active group: {rs['group_id']} | {rs['condition']}")
            if st.button("End research session"):
                log_event(group_id=rs["group_id"], session_id=rs["session_id"],
                          condition=rs["condition"], event_type="session_ended")
                st.session_state.research_session = None
                st.session_state.research_seen = set()
                st.rerun()


def research_track(event_type, alert_id=None, details=None, once=False):
    rs = st.session_state.research_session
    if not research_enabled() or rs is None:
        return
    key = (event_type, alert_id)
    if once and key in st.session_state.research_seen:
        return
    log_event(group_id=rs["group_id"], session_id=rs["session_id"],
              condition=rs["condition"], event_type=event_type,
              alert_id=alert_id, details=details)
    if once:
        st.session_state.research_seen.add(key)


DECISION_OPTIONS = ["approve", "reject", "escalate", "request_more_evidence", "defer"]


def fetch_cases() -> int:
    consumer = create_consumer(
        settings, "investigations", None,
        auto_offset_reset="earliest", consumer_timeout_ms=500,
    )
    existing = {c["alert"]["alert_id"] for c in st.session_state.cases}
    count = 0
    processed = 0
    max_messages = 100
    deadline = time.monotonic() + 5.0
    try:
        while processed < max_messages and time.monotonic() < deadline:
            remaining = max(0.1, deadline - time.monotonic())
            batches = consumer.poll(
                timeout_ms=min(500, int(remaining * 1000)),
                max_records=max_messages - processed,
            )
            if not batches:
                break
            for messages in batches.values():
                for message in messages:
                    processed += 1
                    case = message.value
                    alert_id = case.get("alert", {}).get("alert_id")
                    if alert_id and alert_id not in existing:
                        st.session_state.cases.append(case)
                        existing.add(alert_id)
                        count += 1
    finally:
        consumer.close()
    return count


def record_decision(case: dict[str, Any], decision: str, justification: str) -> None:
    alert = case["alert"]
    alert_id = alert["alert_id"]
    record = {
        "alert_id": alert_id,
        "correlation_id": alert.get("correlation_id"),
        "decision": decision,
        "justification": justification.strip(),
        "risk_score": alert.get("risk_score"),
        "rai_recommendation": case.get("rai", {}).get("recommended_action"),
        "meta_ai_disposition": case.get("meta_ai", {}).get("disposition"),
    }
    producer = create_producer(settings)
    try:
        publish(producer, settings.topic("human_decisions"), record)
    finally:
        producer.close()
    AuditStore(
        settings.raw.get("storage", {}).get("audit_jsonl", "data/audit.jsonl"),
        settings.raw.get("storage", {}).get("parquet_directory", "exports"),
    ).append({"human_decision": record})
    st.session_state.decisions[alert_id] = decision
    rs = st.session_state.research_session
    if rs is not None and research_enabled():
        research_track("human_decision", alert_id, {
            "decision": decision,
            "justification_length": len(justification.strip()),
            "decision_latency_seconds": round(time.monotonic() - rs["started"], 2),
        })


def render_decision_form(case: dict[str, Any], *, key_prefix: str) -> None:
    alert_id = case["alert"]["alert_id"]
    current = st.session_state.decisions.get(alert_id)
    if current:
        st.success(f"Decision already recorded: {current}")
        return
    with st.form(key=f"decision-form-{key_prefix}-{alert_id}", clear_on_submit=False):
        decision = st.selectbox("Human decision", DECISION_OPTIONS, key=f"decision-{key_prefix}-{alert_id}")
        justification = st.text_area(
            "Decision justification",
            placeholder="Explain the evidence, uncertainty, or policy rationale for this decision.",
            key=f"justification-{key_prefix}-{alert_id}",
        )
        submitted = st.form_submit_button("Record decision", type="primary")
    if submitted:
        if research_enabled() and st.session_state.get("research_session") is not None and not justification.strip():
            st.error("Research Mode requires a decision justification. Explain the evidence, uncertainty, or policy rationale.")
        else:
            try:
                record_decision(case, decision, justification)
            except Exception as exc:
                st.error(f"Could not record the decision: {exc}")
            else:
                st.success(f"Decision '{decision}' recorded for {alert_id}")
                st.rerun()


def sync_queue_to_active(widget_key: str) -> None:
    selected = st.session_state.get(widget_key)
    if selected:
        st.session_state.selected_alert_id = selected


def load_high_load_metrics() -> pd.DataFrame:
    metrics_path = Path("data/high_load_metrics.jsonl")
    if not metrics_path.exists():
        return pd.DataFrame()
    rows = []
    with open(metrics_path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return pd.DataFrame(rows) if rows else pd.DataFrame()


# -----------------------------------------------------------------------
# TABS
# -----------------------------------------------------------------------
tab_soc, tab_hl = st.tabs(["SOC Cases", "High Load Metrics"])

# -----------------------------------------------------------------------
# TAB 1 — SOC Cases (original Lab 2a content)
# -----------------------------------------------------------------------
with tab_soc:
    if st.button("Fetch new cases from Kafka"):
        try:
            st.success(f"Fetched {fetch_cases()} new cases")
        except Exception as exc:
            st.error(f"Could not fetch cases from Kafka: {exc}")

    cases = st.session_state.cases
    pending_reviews = [
        c for c in cases
        if st.session_state.decisions.get(c["alert"]["alert_id"]) is None
        and (
            bool(c.get("rai", {}).get("human_approval_required"))
            or c.get("meta_ai", {}).get("disposition") == "escalate"
        )
    ]

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Cases", len(cases))
    col2.metric("High Risk", sum(c["alert"].get("risk_score", 0) >= 85 for c in cases))
    col3.metric("Pending Human Review", len(pending_reviews))
    col4.metric("Meta-AI Escalations", sum(c.get("meta_ai", {}).get("disposition") == "escalate" for c in cases))

    if cases:
        cases_by_id = {case["alert"]["alert_id"]: case for case in cases}
        valid_ids = list(cases_by_id)

        if st.session_state.selected_alert_id not in cases_by_id:
            st.session_state.selected_alert_id = (
                pending_reviews[-1]["alert"]["alert_id"] if pending_reviews else valid_ids[-1]
            )

        rows = []
        for case in cases:
            alert = case["alert"]
            event = alert.get("source_event", {})
            alert_id = alert["alert_id"]
            rows.append({
                "alert_id": alert_id,
                "risk_score": alert.get("risk_score"),
                "user": event.get("user"),
                "host": event.get("host"),
                "event_type": event.get("event_type"),
                "fingerprint_z": alert.get("fingerprint", {}).get("max_z_score", 0),
                "provider": case.get("xai", {}).get("provider"),
                "rai_approval_required": case.get("rai", {}).get("human_approval_required", False),
                "meta_ai": case.get("meta_ai", {}).get("disposition"),
                "human_decision": st.session_state.decisions.get(alert_id, "pending"),
            })

        st.subheader("All Cases")
        st.caption("Select a case using the checkbox in the first column.")
        cases_df = pd.DataFrame(rows)
        cases_df.insert(0, "select", cases_df["alert_id"].eq(st.session_state.selected_alert_id))

        editor_key = f"all_cases_editor_{st.session_state.selected_alert_id}"
        edited_df = st.data_editor(
            cases_df, use_container_width=True, hide_index=True, key=editor_key,
            num_rows="fixed",
            disabled=[column for column in cases_df.columns if column != "select"],
            column_config={"select": st.column_config.CheckboxColumn("Select", default=False)},
        )

        checked_ids = edited_df.loc[edited_df["select"], "alert_id"].astype(str).tolist()
        newly_checked_ids = [a for a in checked_ids if a != st.session_state.selected_alert_id]

        if newly_checked_ids:
            st.session_state.selected_alert_id = newly_checked_ids[-1]
            st.rerun()
        elif not checked_ids:
            cases_df.loc[cases_df["alert_id"].eq(st.session_state.selected_alert_id), "select"] = True

        st.info(f"Active alert: {st.session_state.selected_alert_id}")
        active_id = st.session_state.selected_alert_id
        research_track("case_selected", active_id, once=True)

        st.subheader("Human Decision Queue")
        queue_ids = [case["alert"]["alert_id"] for case in reversed(cases)]

        def queue_label(alert_id: str) -> str:
            queue_case = cases_by_id[alert_id]
            alert = queue_case["alert"]
            event = alert.get("source_event", {})
            decision = st.session_state.decisions.get(alert_id)
            approval_required = bool(queue_case.get("rai", {}).get("human_approval_required"))
            meta_escalated = queue_case.get("meta_ai", {}).get("disposition") == "escalate"
            if decision:
                status = f"DECIDED: {decision}"
            elif approval_required or meta_escalated:
                status = "REVIEW REQUIRED"
            else:
                status = "OPTIONAL REVIEW"
            return (f"{status}: {alert_id} | Risk {alert.get('risk_score')} | "
                    f"{event.get('event_type')} | {event.get('host')}")

        active_alert_id = st.session_state.selected_alert_id
        queue_index = queue_ids.index(active_alert_id) if active_alert_id in queue_ids else 0
        queue_widget_key = f"decision_queue_alert_id__{active_alert_id}"

        queue_alert_id = st.selectbox(
            "Selected case for human review", queue_ids, index=queue_index,
            key=queue_widget_key, on_change=sync_queue_to_active,
            args=(queue_widget_key,), format_func=queue_label,
        )

        if queue_alert_id != st.session_state.selected_alert_id:
            st.session_state.selected_alert_id = queue_alert_id
            st.rerun()

        queue_case = cases_by_id[queue_alert_id]
        queue_decision = st.session_state.decisions.get(queue_alert_id)
        queue_requires_review = (
            bool(queue_case.get("rai", {}).get("human_approval_required"))
            or queue_case.get("meta_ai", {}).get("disposition") == "escalate"
        )

        if queue_decision:
            st.success(f"Human decision already recorded: {queue_decision}")
        elif queue_requires_review:
            st.warning("This case requires human review.")
        else:
            st.info("This case does not require mandatory approval, but an analyst may still review it.")

        st.write("### XAI Explanation")
        st.write(queue_case.get("xai", {}).get("plain_language_explanation", "No explanation available."))

        if research_enabled() and st.session_state.research_session is not None:
            st.caption("Research actions (optional): record what the group actually examined or questioned.")
            r1, r2, r3 = st.columns(3)
            if r1.button("I inspected evidence", key=f"r_evidence_{queue_alert_id}"):
                research_track("evidence_inspected", queue_alert_id)
            if r2.button("I examined XAI", key=f"r_xai_{queue_alert_id}"):
                research_track("xai_inspected", queue_alert_id)
            if r3.button("I examined Meta-AI", key=f"r_meta_{queue_alert_id}"):
                research_track("meta_ai_inspected", queue_alert_id)
            r4, r5, r6 = st.columns(3)
            if r4.button("I examined RAI", key=f"r_rai_{queue_alert_id}"):
                research_track("rai_inspected", queue_alert_id)
            if r5.button("Challenge AI", key=f"r_challenge_{queue_alert_id}"):
                research_track("ai_challenged", queue_alert_id)
            if r6.button("Request evidence", key=f"r_request_{queue_alert_id}"):
                research_track("additional_evidence_requested", queue_alert_id)

        st.write("### Evidence")
        st.write(queue_case.get("xai", {}).get("evidence", []))

        left, right = st.columns(2)
        with left:
            st.write("### RAI Decision")
            st.json(queue_case.get("rai", {}))
        with right:
            st.write("### Meta-AI Review")
            st.json(queue_case.get("meta_ai", {}))

        st.divider()
        st.write("### Analyst Decision")
        render_decision_form(queue_case, key_prefix="queue")

        st.subheader("Case Details")
        selected_case = cases_by_id[st.session_state.selected_alert_id]
        alert = selected_case["alert"]
        correlation_id = alert.get("correlation_id", "not available")
        st.caption(f"Alert ID: {st.session_state.selected_alert_id} | Correlation ID: {correlation_id}")

        st.write("### XAI Explanation")
        st.write(selected_case.get("xai", {}).get("plain_language_explanation", "No explanation available."))
        st.write("### Evidence")
        st.write(selected_case.get("xai", {}).get("evidence", []))

        left, right = st.columns(2)
        with left:
            st.write("### RAI Decision")
            st.json(selected_case.get("rai", {}))
        with right:
            st.write("### Meta-AI Review")
            st.json(selected_case.get("meta_ai", {}))

        st.divider()
        st.write("### Human Decision")
        render_decision_form(selected_case, key_prefix="details")
    else:
        st.info("No cases yet. Start Redpanda, telemetry, detector, and orchestrator, then fetch cases.")

# -----------------------------------------------------------------------
# TAB 2 — High Load Metrics (Lab 2b)
# -----------------------------------------------------------------------
with tab_hl:
    st.subheader("High Load Metrics")

    col_btn, col_status = st.columns([1, 3])
    if col_btn.button("Refresh high-load metrics"):
        st.rerun()

    df_all = load_high_load_metrics()

    if df_all.empty:
        st.info("No high-load metrics yet. Run a telemetry profile to generate data.")
    else:
        # Pick latest run_id
        all_run_ids = df_all["run_id"].unique().tolist()
        selected_run = col_status.selectbox("Run ID", all_run_ids, index=len(all_run_ids) - 1)
        df = df_all[df_all["run_id"] == selected_run].copy().reset_index(drop=True)

        profile = df["profile"].iloc[-1] if "profile" in df.columns else "unknown"
        st.caption(f"Run ID: {selected_run} | Profile: {profile} | Snapshots: {len(df)}")

        # System status indicator
        last = df.iloc[-1].to_dict()
        status = last.get("system_status", "Unknown")
        color = {"Normal": "green", "High Load": "orange", "Overloaded": "red"}.get(status, "gray")
        col_status.markdown(f"**System Status:** :{color}[**{status}**]")

        # --- Summary metrics row ---
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Generator events/s", f"{last.get('generator_events_per_sec', 0):.1f}")
        m2.metric("Detector events/s", f"{last.get('detector_events_per_sec', 0):.1f}")
        m3.metric("Orchestrator alerts/s", f"{last.get('orchestrator_alerts_per_sec', 0):.2f}")
        m4.metric("Detector util %", f"{last.get('detector_utilization_pct', 0):.0f}%")
        m5.metric("Orchestrator util %", f"{last.get('orchestrator_utilization_pct', 0):.0f}%")

        m6, m7, m8, m9 = st.columns(4)
        m6.metric("E2E latency ms", f"{last.get('e2e_latency_ms', 0):.0f}")
        m7.metric("Ingress backlog", f"{last.get('ingress_backlog_estimate', 0):.0f}")
        m8.metric("Alert backlog", f"{last.get('alert_backlog_estimate', 0):.0f}")
        m9.metric("Generated / Detected / Orchestrated",
                  f"{int(last.get('total_generated', 0))} / "
                  f"{int(last.get('total_detected', 0))} / "
                  f"{int(last.get('total_orchestrated', 0))}")

        # --- Throughput chart ---
        st.write("#### Throughput Over Time (events/s)")
        throughput_cols = [c for c in [
            "generator_events_per_sec", "detector_events_per_sec", "orchestrator_alerts_per_sec"
        ] if c in df.columns]
        if throughput_cols:
            st.line_chart(df[throughput_cols], use_container_width=True)

        # --- Backlog chart ---
        st.write("#### Backlog Over Time (estimated queue depth)")
        backlog_cols = [c for c in ["ingress_backlog_estimate", "alert_backlog_estimate"] if c in df.columns]
        if backlog_cols:
            st.line_chart(df[backlog_cols], use_container_width=True)

        # --- Latency decomposition chart ---
        st.write("#### Latency Decomposition (ms)")
        latency_cols = [c for c in [
            "detector_queue_wait_ms", "detector_processing_ms",
            "orchestrator_queue_wait_ms", "orchestrator_processing_ms",
        ] if c in df.columns]
        if latency_cols:
            st.bar_chart(df[latency_cols], use_container_width=True)

        # --- Full measurement table ---
        st.write("#### All Snapshots")
        display_cols = [c for c in [
            "snapshot_seq", "ts", "profile",
            "generator_events_per_sec", "detector_events_per_sec", "orchestrator_alerts_per_sec",
            "detector_utilization_pct", "orchestrator_utilization_pct",
            "ingress_backlog_estimate", "alert_backlog_estimate",
            "detector_queue_wait_ms", "detector_processing_ms",
            "orchestrator_queue_wait_ms", "orchestrator_processing_ms",
            "e2e_latency_ms", "system_status",
            "total_generated", "total_detected", "total_orchestrated",
        ] if c in df.columns]
        st.dataframe(df[display_cols], use_container_width=True, hide_index=True)

        # --- Download CSV ---
        csv_data = df[display_cols].to_csv(index=False)
        st.download_button(
            label="Download metrics CSV (lab2b_high_load_metrics.csv)",
            data=csv_data,
            file_name=f"lab2b_high_load_metrics_{selected_run}.csv",
            mime="text/csv",
        )
