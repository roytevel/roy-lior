# Lab 2b Report — High-Load Cybersecurity with Morpheus Lite

**Lab:** Morpheus Lite High-Load Pipeline  
**Group Members:** Roy Tevel - רואי טבל | Lior Levin - ליאור לווין  
**Runs:** first session 22 Nov 2026 (dashboard readings only, Appendix A); clean re-runs with raw exports 15 Dec 2026 (this report's main data)

---

## Summary

We ran all five load profiles (baseline, normal, burst, sustained, attack_surge) on the Morpheus Lite pipeline (generator → Kafka/Redpanda → detector → orchestrator) and exported the raw per-event metric snapshots of every run. All statistics below are recomputed from those raw exports by `analyze_lab2b.py`.

Main findings:

1. **Only the burst profile creates a real queue, and it is at the detector.** Detector queue wait averages 771 ms (max 2,055 ms) against 6.8 ms of processing; 99.1% of end-to-end latency is queue wait. In every other profile queue wait is a few ms and processing time dominates.
2. **The "burst" is a 250-event spike, not 50 events/s.** After each 5-second pause the generator sends ~250 events back-to-back (Part 3), the detector (≈130 events/s peak) needs ≈2 s to drain them, so queue wait ≈ backlog / service rate = 250 / 130 ≈ 1.9 s.
3. **The dashboard's utilization is a rate divided by a configured capacity (detector 30 events/s, orchestrator 5 alerts/s), not measured CPU time.** The orchestrator shows ~100% from 5 alerts/s upward, yet its processing time is 0.04–0.1 ms and it never queues. "Overloaded" in D and E therefore means "above the configured budget", not "falling behind".
4. **The detector's alert rate depends on its fingerprint state**, which changes how hard the orchestrator is hit (Part 4).

---

## Part 1 — Environment and Method

- Redpanda v24.1.5 via Docker Compose (`redpanda` healthy), Python virtual environment, macOS.
- Components run as separate processes: detector (`morpheus_lite_detector.py`, Isolation Forest + user fingerprinting), agent orchestrator (`agent_orchestrator.py`), generator (`telemetry_generator.py`).
- The re-runs were executed with a script in a clean copy of the lab folder so that our Lab 2a data was untouched. **Before every experiment** it: stopped detector and orchestrator; deleted `data/high_load_metrics.jsonl`, `data/run_stats.json` and `data/detector_stats.json`; restored `data/fingerprint_profiles.json` to the committed Lab 2a version; restarted detector and orchestrator; waited for their readiness messages plus 10 s for the Kafka consumers to join; ran the generator; waited until the metrics file stopped growing; saved the raw snapshots.
- Why this matters: the raw file we kept from our first session (experiment E) contains 64 snapshots labelled `sustained` carried over from D through a stale `run_stats.json`, so that session's isolation was incomplete (Appendix A).
- Run IDs: A `61920997`, B `ca24912d`, C `57bb08e3`, D `2bd77466`, E `06421189`.
- One run per profile (plus the first-session run, which gives a rough replication check, Appendix A).

---

## Part 2 — Results (recomputed from raw exports)

Values are means over all snapshots of the run unless stated. Raw data: `data/lab2b_high_load_metrics_<run_id>.csv`; summary: `summary_table.csv` and `lab2b_high_load_metrics.csv`.

| Measure | A baseline | B normal | C burst | D sustained | E attack_surge |
|---|---|---|---|---|---|
| Events (target) | 120 | 500 | 2000 | 5000 | 5000 |
| Generated events/s | 1.03 | 5.03 | 49.43 | 25.02 | 25.02 |
| Detector events/s | 1.01 | 5.07 | 98.80 | 25.58 | 25.59 |
| Orchestrator alerts/s | 0.96 | 5.08 | 98.67 | 25.47 | 25.46 |
| Detector utilization (dashboard, %) | 3.4 | 16.9 | 92.5 | 85.1 | 85.2 |
| Orchestrator utilization (dashboard, %) | 19.3 | 99.5 | 100 | 100 | 100 |
| Peak ingress backlog (est.) / capacity | 0 / 1000 | 0.3 / 1000 | **254.8** / 1000 | 3.3 / 1000 | 4.6 / 1000 |
| Peak alert backlog (est.) / capacity | 0.3 / 100 | 0.8 / 100 | 9.2 / 100 | 2.6 / 100 | 4.1 / 100 |
| Detector queue wait, mean / max (ms) | 5.3 / 9.8 | 5.7 / 50.9 | **771 / 2055** | 2.4 / 129.7 | 2.4 / 109.6 |
| Detector processing (ms) | 18.5 | 20.0 | 6.8 | 10.5 | 10.2 |
| Orchestrator queue wait (ms) | 5.9 | 4.1 | 3.9 | 2.7 | 2.8 |
| Orchestrator processing (ms) | 0.10 | 0.08 | 0.04 | 0.05 | 0.06 |
| E2E latency mean / p95 / max (ms) | 29.9 / 33.5 / 179 | 29.9 / 33.9 / 164 | **782 / 1843 / 2064** | 15.6 / 17.5 / 294 | 15.4 / 17.0 / 356 |
| Queue wait share of E2E | 38% | 33% | **99.1%** | 33% | 34% |
| Generated / Detected / Orchestrated | 120 / 120 / 114 | 500 / 500 / 494 | 2000 / 2000 / 1994 | 5000 / 5000 / 4994 | 5000 / 5000 / 4994 |

Notes: E2E equals the sum of the four latency components in every snapshot. Backlogs are the dashboard's *estimates* (queue wait × rate, Part 5). The orchestrator counts 6 fewer alerts than the detector in every run; the constant 6 is consistent with the orchestrator's consumer joining the alerts topic slightly after the first alerts were published (the topic is read from `latest`). We did not verify this.

### Experiment A — Baseline (120 events, 1 event/s)
Everything is idle: detector at 3.4% of its configured capacity, both backlogs ≈ 0, queue waits 5–6 ms. E2E ≈ 30 ms is mostly detector processing (18.5 ms). Processing, not queueing, is the largest component.

![A latency decomposition](charts/baseline_61920997_latency.png)

### Experiment B — Normal load (500 events, 5 events/s)
Still no queue: detector queue wait 5.7 ms (max 51 ms), backlog ≤ 0.3. Detector utilization rises to 17%. The orchestrator shows 99.5% because 5.08 alerts/s equals its configured 5/s, while its processing time is 0.08 ms and its queue wait 4 ms, so the dashboard label "Overloaded" (99.8% of B's snapshots) is a configuration artifact, not a performance problem.

![B latency decomposition](charts/normal_ca24912d_latency.png)

### Experiment C — Burst (2000 events)
The only run with real queueing. Four spikes occur at t ≈ 10, 20, 30 and 40 s; each raises the ingress backlog to 246, 255, 236 and 245 events and the detector queue wait to 1,930, 1,970, 2,055 and 1,892 ms, and drains in ≈3 s (≈130 events/s). Between spikes the backlog is ≈0. Orchestrator queue wait stays ≈4 ms: the orchestrator is *not* the bottleneck even at ~130 alerts/s. No events were lost.

![C throughput](charts/burst_57bb08e3_throughput.png)
![C backlog](charts/burst_57bb08e3_backlog.png)
![C latency decomposition](charts/burst_57bb08e3_latency.png)

(The x-axes are snapshot index, one snapshot per processed event, not seconds; times above are from the snapshot timestamps.)

### Experiment D — Sustained (5000 events, 25 events/s)
At 25 events/s the detector reports 85% of its configured 30 events/s, but it keeps up completely: queue wait 2.4 ms (p95 3.0 ms), backlog ≈0, E2E 15.6 ms (p95 17.5 ms). The max E2E of 294 ms comes from isolated spikes, not a trend.

![D latency decomposition](charts/sustained_2bd77466_latency.png)

### Experiment E — Attack surge (5000 events, 25 events/s)
Same event rate as D, and the same result: detector queue wait 2.4 ms, backlog ≤ 4.6, E2E 15.4 ms (max 356 ms). In this clean re-run the orchestrator received 25.46 alerts/s, the same as in D (Part 4), so E did **not** reproduce the ~3.3× higher orchestrator load we saw in the first session.

![E latency decomposition](charts/attack_surge_06421189_latency.png)

Charts for every run (`*_throughput.png`, `*_backlog.png`, `*_latency.png`) are in `charts/`.

---

## Part 3 — Why the "burst" profile creates a 250-event spike

The profile is configured as 50 events/s, 5 s on, 5 s off. In `telemetry_generator.py` the sleep after each event is computed from the *total* elapsed time since the run started (`target_elapsed = sent / rate`). After a 5-second pause the generator is 5 s "behind schedule", so it sends the next ~250 events without sleeping until it catches up. The detector therefore receives ≈250 events almost at once every 10 s. Evidence from the raw data: the peak ingress backlog (236–255) matches 5 s × 50 events/s = 250, and the maximum queue wait (≈1.9–2.1 s) matches 250 events / ≈130 events/s drain rate. This also explains why the average generated rate is 49 events/s but the queue is large: the *instantaneous* arrival rate is far above the detector's service rate.

---

## Part 4 — Bottleneck Identification

| Experiment | First stage to saturate (queueing evidence) | First stage to exceed configured capacity | Evidence |
|---|---|---|---|
| A — Baseline | none | none | Both utilizations < 20%, backlog 0 |
| B — Normal | none | Orchestrator (5.08 vs 5 alerts/s configured) | Queue waits 4–6 ms, backlog ≤ 0.8 |
| C — Burst | **Detector** | Detector (peak 131.8 events/s vs 30 configured) and orchestrator | Detector queue wait 771 ms mean / 2,055 ms max, ingress backlog 255; orchestrator queue wait 3.9 ms |
| D — Sustained | none | Orchestrator (25.5 vs 5 alerts/s) | Queue waits ≈ 2.5 ms, backlog ≤ 3.3, E2E 15.6 ms |
| E — Attack surge | none | Orchestrator (25.5 vs 5 alerts/s) | Queue waits ≈ 2.5 ms, backlog ≤ 4.6, E2E 15.4 ms |

**Alert rate is state-dependent.** In the clean re-runs essentially every event became an alert (orchestrated ≈ detected), whereas in the first session only 31% (A), 28% (D) and 93% (E) did. Between the two sessions the only difference we know of is the detector's per-user fingerprint state (`data/fingerprint_profiles.json`: restored to the committed Lab 2a state here, accumulated from earlier runs in the first session). The detector log in the re-runs shows nearly every event flagged by "user-specific fingerprint deviation". We did not isolate the exact cause, but the consequence is clear: the orchestrator's workload per event is not controlled by the profile's `attack_prob` alone, and `attack_prob` (ground truth) must not be confused with the alert rate (detector output).

---

## Part 5 — How the Dashboard Numbers Are Computed

From `agent_orchestrator.py` and `config/settings.yaml`:

| Dashboard value | Actual definition | Consequence |
|---|---|---|
| Detector / Orchestrator utilization % | `min(100, rate / configured_capacity × 100)`; configured capacities 30 events/s and 5 alerts/s | Not CPU busy time. 25.59 / 30 = 85%. The orchestrator is pegged at 100% for ≥5 alerts/s. |
| System status "Overloaded" | utilization > 90% or ingress backlog > 500 or alert backlog > 50 | B, C, D, E are "Overloaded" mostly through the orchestrator's configured 5/s. |
| Backlog estimate | `queue_wait_ms × rate / 1000` | Estimate, not a counted queue length (hence non-integers). |
| Orchestrator alerts/s | sliding window over the last 50 alerts | Can briefly exceed the detector rate. |
| Generated / Detected counters | `run_stats.json` / `detector_stats.json`, written periodically | Final dashboard counters can lag the true totals (first session: 4990 and 4900 vs 5000). |
| Orchestrated count | one snapshot per processed alert | Equals the number of snapshots. |

The first snapshots of each run (6 to 94 of them) have `profile = unknown` and generator rate 0 because the generator had not yet written `run_stats.json`. They are real events and are kept for latency and backlog statistics; the generator-rate mean excludes zeros.

---

## Part 6 — Reflection

**1. Which stage saturated first, and what evidence supports your conclusion?**  
It depends on the definition. *By queueing evidence* only the detector saturates, and only in the burst profile: queue wait 771 ms mean (max 2,055 ms) versus 6.8 ms processing, ingress backlog up to 255 events, while the orchestrator's queue wait stays at ≈4 ms even at ~130 alerts/s. *By the dashboard's configured capacities* the orchestrator crosses its limit first (5 alerts/s, already in B), but its measured processing time (0.04–0.1 ms) and empty queue show that this limit is far below what it can actually do. The detector is the real compute bottleneck: ≈7–20 ms per event, ≈130 events/s peak.

**2. Did queue wait or processing time contribute more to total latency?**  
Both occur. In baseline, normal, sustained and attack_surge, processing is the larger part (62–67% of E2E, mostly the detector's 10–20 ms) because there is no queue. In burst, queue wait is 99.1% of E2E (771 of 782 ms on average; 98.6% is the detector's queue). So processing time sets the latency floor, and queue wait determines how far above the floor an overload pushes it.

**3. Why can latency rise even when the machine is not at 100% CPU utilization?**  
Latency depends on the arrival pattern, not average load. In burst the *average* generated rate is 49 events/s, and the detector's average throughput is 99 events/s, yet latency reaches 2 s because arrivals come as 250-event spikes (Part 3); queue wait ≈ backlog / service rate. Moreover, the dashboard's "utilization" is a rate / configured-capacity ratio, so it can read 85% (D) with a 2 ms queue or 100% (orchestrator) with a 0.05 ms processing time. Queue wait and backlog, not utilization, tell us whether a stage is falling behind.

**4. Why does the attack-surge profile stress the orchestrator more than a normal profile with the same event count?**  
In principle because a 60% ground-truth attack probability makes the detector flag more events, and each alert costs the orchestrator an XAI/RAI/Meta-AI pass. In the first session this appeared as 4,638 alerts in E versus 1,404 in D (3.3×). In the clean re-run it did **not** reproduce: both D and E sent ~25.5 alerts/s to the orchestrator because the detector flagged almost every event in both (Part 4). We therefore cannot claim, from our clean data, that attack_surge stresses the orchestrator more; what we can say is that the orchestrator's load is set by the detector's alert rate, which depends on detector state as well as on the attack probability. Even at ~25 alerts/s the orchestrator's queue wait was ≈2.8 ms, so with the deterministic provider used in this lab the orchestrator is not near a real limit.

**5. When is early filtering beneficial, and what security risk can overly aggressive filtering create?**  
Early filtering helps when the downstream stage is expensive per item. Here the detector acts as the filter in front of the orchestrator. The risk of an aggressive threshold is false negatives: a low-scoring real attack is dropped before deep analysis. Our alert-rate observation (Part 4) also shows the opposite failure: a filter that flags almost everything (≈100% alerts in the re-runs) filters nothing, and the downstream stage receives the full event rate.

**6. Is graceful degradation preferable to attempting full analysis of every event? Justify your answer.**  
Yes. In burst the pipeline survived because Kafka buffered the spike (no event lost, all 2000 processed), but each event waited up to 2 s. If the spike were larger than the 1000-event ingress capacity or lasted longer, the queue would overflow or latency would grow without bound. A better design processes high-risk events first and samples or defers low-risk ones, so the SOC still sees the important alerts quickly during a surge.

**7. Which metric would you use to trigger backpressure, and why?**  
Detector queue wait (ms), measured per event, with a threshold of about 500 ms. It rose with every spike in C (mean 771 ms, max 2,055 ms) while the dashboard's utilization stayed ambiguous (92% average, pegged at 100%) and the configured-capacity-based status said "Overloaded" in four of five experiments, including ones with no queue. Queue wait directly measures the user-visible delay and starts rising before the backlog fills.

---

## Part 7 — Engineering Recommendation

Scale the **detector**, not the orchestrator. Partition the ingress topic and run a detector consumer group: to absorb a 250-event spike with queue wait below 500 ms we need a drain rate of ≈250 / 0.5 s = 500 events/s, i.e. roughly 4 detector workers at ≈130 events/s each (to be confirmed by re-measurement). Partition by `user` so per-user fingerprint updates stay ordered. Additionally: (a) trigger backpressure/shedding on detector queue wait; (b) recalibrate the configured capacities in `settings.yaml` to measured values (detector ≈130 events/s, orchestrator ≫ 5 alerts/s) so "Overloaded" means something; (c) fix the generator's catch-up behaviour if the intent is a steady 50 events/s burst. Trade-off: more workers add coordination overhead and, if partitioned incorrectly, break correlation of events from the same user.

---

## Part 8 — Limitations and Reproducibility

- One clean run per profile; the first-session run (Appendix A) is a rough replication but with a different detector state.
- Utilization and backlog are the dashboard's estimates, not measured CPU time or counted queue lengths.
- We did not identify the exact cause of the alert-rate difference between sessions (fingerprint state is the main suspect), nor the constant 6-alert gap between detector and orchestrator counts.
- The orchestrator's processing times reflect the lab's deterministic XAI provider; an LLM-backed provider would change the orchestrator results.
- Reproduce: follow Part 1, export `data/high_load_metrics.jsonl` (or the dashboard CSV download) after each run, put the CSVs into `data/`, run `python3 analyze_lab2b.py` (needs `matplotlib` for charts). Original JSONL snapshots are in `data/jsonl_original/`; generator/detector stats files in `data/stats/`.

---

## Appendix A — First session (22 Nov 2026), dashboard readings

These are end-of-run dashboard values from our first session (screenshots in `photos/`). Raw exports were not kept except for E, so we treat them as secondary evidence. Their tables are consistent with the re-runs for A, B, D (detector ≈ 1 / 5 / 25.5 events/s; 3.4 / 17 / 85% utilization; D E2E 15.06 vs 15.6 ms) and for C (peak backlog 244 vs 255; max queue wait 2,188 ms ≈ the re-run's maximum 2,055 ms rather than its mean).

| Experiment | Run ID | Detector queue wait (ms) | E2E (ms) | Generated / Detected / Orchestrated | Final status |
|---|---|---|---|---|---|
| A baseline | 00402401 | 2.04 | 16.64 | 120 / 120 / 37 | Normal |
| B normal | ec5f5c01 | 4.55 | 26.22 | 500 / 490 / 116 | Normal |
| C burst | 0f7f374f | 2187.5 | 2197.57 | 2000 / 2000 / 493 | Overloaded |
| D sustained | 4b320061 | 1.94 | 15.06 | 5000 / 4990 / 1404 | Overloaded |
| E attack_surge | c4b16bcf | 1.96 | 15.09 | 5000 / 5000 / 4638 | Overloaded |

Differences from the re-runs: the first session's alert counts (37, 116, 493, 1404, 4638 of the events) are far lower than the re-runs' (≈ all events), and the C and D screenshots were captured before the run finished (generated counter 1700 and 4900), so their counters differ from the final table. First-session E raw snapshots: 4,638 snapshots of which 64 were stale `sustained` snapshots from D; the recomputed means (E2E 16.3 ms, orchestrator queue wait 2.8 ms) agree with the re-run.

![Run 1 burst](photos/experiment_C_1.png)
![Run 1 sustained](photos/experiment_D_1.png)

---

## Submission Checklist

- [x] `lab2b_high_load_metrics.csv` — summary of the five re-runs, computed from raw snapshots
- [x] `data/lab2b_high_load_metrics_<run_id>.csv` — raw per-snapshot export for each of the five runs
- [x] `analyze_lab2b.py`, `summary_table.csv` — statistics script and output
- [x] `charts/` — throughput, backlog and latency charts for every run
- [x] Screenshots from the first session (`photos/`)
- [x] Bottleneck identified per profile, evidence from queue wait and backlog
- [x] Reflection answers and engineering recommendation
- [x] Limitations and reproduction steps
