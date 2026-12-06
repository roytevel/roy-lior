# Lab 2b Report — High-Load Cybersecurity with Morpheus Lite

**Date:** November 22, 2026  
**Lab:** Morpheus Lite High-Load Pipeline  
**Group Members:** Roy Tevel - רואי טבל | Lior Levin - ליאור לווין  

---

## Part 1 — Environment Setup

The lab environment was set up successfully. Redpanda was running via Docker Compose (v24.1.5) with both `redpanda` and `redpanda-console` healthy. A fresh Python virtual environment was created and all 11 tests passed before starting.

The following services were launched as separate background processes:
- **Redpanda** — Kafka-compatible message broker on port 19092
- **Detector** (`morpheus_lite_detector.py`) — Isolation Forest + user fingerprinting
- **Agent Orchestrator** (`agent_orchestrator.py`) — threat hunting, XAI, RAI, Meta-AI
- **Dashboard** (`dashboard.py`) — Streamlit UI on port 8501
- **Generator** (`telemetry_generator.py`) — produces synthetic security events per profile

Each experiment followed the clean procedure: stop all components, delete `data/high_load_metrics.jsonl`, restart detector and orchestrator, confirm the readiness messages, then start the generator.

---

## Part 2 — Experiment Results

### Experiment A — Baseline (120 events)

```
python3 telemetry_generator.py --profile baseline --events 120
```

| Measure | Value |
|---|---|
| Run ID | 00402401 |
| Generated events/s | 1.01 |
| Detector events/s | 1.02 |
| Orchestrator alerts/s | 0.31 |
| Detector utilization | 3.4% |
| Orchestrator utilization | 6.2% |
| Peak ingress backlog / capacity | 0 / 1000 |
| Peak alert backlog / capacity | 0 / 100 |
| Detector queue wait | 2.04 ms |
| Detector processing latency | 12.13 ms |
| Orchestrator queue wait | 2.40 ms |
| Orchestrator processing latency | 0.07 ms |
| Full-pipeline E2E latency | 16.64 ms |
| Final system status | Normal |
| Generated / Detected / Orchestrated | 120 / 120 / 37 |

**Observations:**

Everything looked calm here. 1 event per second is well within what the pipeline can handle. Both backlogs stayed at zero throughout and utilization was under 10% for both stages. The E2E latency of ~17ms was essentially just the actual processing time — there was no waiting in queues at all. Only 37 out of 120 events became alerts, which matches the ~12% attack probability of the baseline profile.

![Baseline — throughput and system status](photos/experiment_A_1.png)
![Baseline — latency decomposition](photos/experiment_A_2.png)

---

### Experiment B — Normal Operational Load (500 events)

```
python3 telemetry_generator.py --profile normal --events 500
```

| Measure | Value |
|---|---|
| Run ID | ec5f5c01 |
| Generated events/s | 5.01 |
| Detector events/s | 5.11 |
| Orchestrator alerts/s | 1.09 |
| Detector utilization | 17.0% |
| Orchestrator utilization | 21.8% |
| Peak ingress backlog / capacity | 0 / 1000 |
| Peak alert backlog / capacity | 0 / 100 |
| Detector queue wait | 4.55 ms |
| Detector processing latency | 17.16 ms |
| Orchestrator queue wait | 4.42 ms |
| Orchestrator processing latency | 0.09 ms |
| Full-pipeline E2E latency | 26.22 ms |
| Final system status | Normal |
| Generated / Detected / Orchestrated | 500 / 490 / 116 |

**Observations:**

At 5 events/s the pipeline was still comfortable. Utilization jumped a bit compared to baseline but both stages stayed well under 25%. Backlogs remained empty. The E2E latency went up slightly to ~26ms, which makes sense because there are more events competing for processing. Queue wait was now around 4-5ms instead of 2ms, but that is still negligible. 490 out of 500 generated events were detected; the 10-event gap reflects events that passed through the pipeline before the run-ID snapshot was registered at startup. The final backlogs were empty.

![Normal load — throughput](photos/experiment_B_1.png)
![Normal load — metrics table](photos/experiment_B_2.png)

---

### Experiment C — Burst Load (2000 events)

```
python3 telemetry_generator.py --profile burst --events 2000
```

| Measure | Value |
|---|---|
| Run ID | 0f7f374f |
| Generated events/s | 49.55 |
| Detector events/s | 111.76 |
| Orchestrator alerts/s | 33.64 |
| Detector utilization | 100% |
| Orchestrator utilization | 100% |
| Peak ingress backlog / capacity | 244 / 1000 |
| Peak alert backlog / capacity | 0.1 / 100 |
| Detector queue wait | 2187.5 ms |
| Detector processing latency | 6.44 ms |
| Orchestrator queue wait | 3.58 ms |
| Orchestrator processing latency | 0.05 ms |
| Full-pipeline E2E latency | 2197.57 ms |
| Final system status | Overloaded |
| Generated / Detected / Orchestrated | 2000 / 2000 / 493 |

**Observations:**

This one was very visible in the dashboard. During the burst phase (50 events/s for 5 seconds) the ingress backlog shot up quickly because the detector could not keep up with the incoming rate. During the pause phase (5 seconds of no events) the backlog drained back down as the detector caught up. This pattern repeated several times during the run.

The detector queue wait reached 2187ms. This is the key measurement — the event was sitting in the Kafka queue for over 2 seconds before the detector even started looking at it. The actual processing time was only 6ms. So almost all of the 2197ms E2E latency was just waiting in the queue, not actual work being done.

This is a good example of how buffering decouples the producer from the consumer. Kafka held the events during the burst so none were dropped, and the detector worked through them during the pause. The pipeline survived, but with high latency during the burst.

![Burst — backlog growth and drain pattern](photos/experiment_C_1.png)
![Burst — latency decomposition showing queue wait dominance](photos/experiment_C_2.png)

---

### Experiment D — Sustained High Load (5000 events)

```
python3 telemetry_generator.py --profile sustained --events 5000
```

| Measure | Value |
|---|---|
| Run ID | 4b320061 |
| Generated events/s | 25.0 |
| Detector events/s | 25.49 |
| Orchestrator alerts/s | 7.67 |
| Detector utilization | 85% |
| Orchestrator utilization | 100% |
| Peak ingress backlog / capacity | 0 / 1000 |
| Peak alert backlog / capacity | 0 / 100 |
| Detector queue wait | 1.94 ms |
| Detector processing latency | 10.56 ms |
| Orchestrator queue wait | 2.46 ms |
| Orchestrator processing latency | 0.10 ms |
| Full-pipeline E2E latency | 15.06 ms |
| Final system status | Overloaded |
| Generated / Detected / Orchestrated | 5000 / 4990 / 1404 |

**Observations:**

At 25 events/s sustained, the detector was working hard at 85% utilization but kept up. The orchestrator however hit 100% and fell behind — it only processed 1404 alerts out of approximately 1534 expected (7.67 alerts/s × ~200 s run duration), meaning roughly 130 alerts were still queued when the run ended. This means the orchestrator was the bottleneck, not the detector.

The interesting thing here is that the queue waits were actually quite short (under 3ms) even though utilization was at 100%. This is because the orchestrator was handling approximately the right number of alerts to stay roughly even, just barely. The backlog estimates stayed low, but orchestration was clearly not finishing everything.

![Sustained load — orchestrator saturation](photos/experiment_D_1.png)
![Sustained load — throughput comparison](photos/experiment_D_2.png)

---

### Experiment E — Adversarial Attack Surge (5000 events)

```
python3 telemetry_generator.py --profile attack_surge --events 5000
```

| Measure | Value |
|---|---|
| Run ID | c4b16bcf |
| Generated events/s | 25.0 |
| Detector events/s | 25.48 |
| Orchestrator alerts/s | 25.49 |
| Detector utilization | 84.9% |
| Orchestrator utilization | 100% |
| Peak ingress backlog / capacity | 0 / 1000 |
| Peak alert backlog / capacity | 0.1 / 100 |
| Detector queue wait | 1.96 ms |
| Detector processing latency | 10.91 ms |
| Orchestrator queue wait | 2.17 ms |
| Orchestrator processing latency | 0.06 ms |
| Full-pipeline E2E latency | 15.09 ms |
| Final system status | Overloaded |
| Generated / Detected / Orchestrated | 5000 / 5000 / 4638 |

**Observations:**

Same event rate as experiment D (25/s) but with 60% attack probability instead of 15%. The detector utilization was almost identical to D (~85%) because it processes every event regardless of whether it triggers an alert. The big difference showed up at the orchestrator — it processed 4638 alerts compared to only 1404 in D. That is about 3.3 times more load on the orchestrator with the same number of incoming events.

The orchestrator alerts/s reached 25.49 — essentially matching the full event rate, because almost every event became an alert. Under a normal attack rate the orchestrator only sees ~15% of events as alerts, so at the same 25/s input it processes ~3-4 alerts/s. Here it was flooded with 25 alerts/s.

![Attack surge — orchestrator fully saturated](photos/experiment_E_1.png)
![Attack surge — throughput showing generator vs orchestrator alignment](photos/experiment_E_2.png)

---

## Part 3 — Bottleneck Identification

| Experiment | First Saturated Stage | Evidence |
|---|---|---|
| A — Baseline | None | Both utilizations under 7%, backlogs zero |
| B — Normal | None | Utilizations under 22%, backlogs zero |
| C — Burst | Detector (during burst) | Detector hit 100% util, queue wait reached 2187ms, ingress backlog 244 |
| D — Sustained | Orchestrator | Orchestrator at 100%, only 1404/~1750 alerts processed, detector at 85% |
| E — Attack Surge | Orchestrator | Orchestrator at 100%, 3.3× more alerts than D at same event rate |

---

## Part 4 — Reflection

**1. Which stage saturated first, and what evidence supports your conclusion?**

In the burst experiment (C) the detector was the first to saturate — the queue wait jumped to over 2 seconds which means events were piling up faster than the detector could read them. In the sustained (D) and attack surge (E) experiments the orchestrator saturated first. The detector stayed at 85% utilization while the orchestrator hit 100%. In experiment D the orchestrator only finished 1404 out of roughly 1750 expected alerts, which shows it could not keep up. The detector managed to process all 4990 events.

**2. Did queue wait or processing time contribute more to total latency?**

It really depends on the experiment. In the burst profile (C), queue wait completely dominated — 2187ms wait vs only 6ms of actual processing. This makes sense because events were stacking up in Kafka during the burst faster than the detector could consume them. In the baseline and normal profiles, processing time was actually the larger component because there was no queue buildup at all. The lesson here is that under normal conditions you see real processing time, but under overload the queue wait can dwarf everything else.

**3. Why can latency rise even when the machine is not at 100% CPU utilization?**

A stage can be at 85% CPU but still cause rising latency if the arrival rate is higher than the service rate. Even a small difference — say 25 events/s coming in and only 22/s being processed — will cause the queue to grow continuously. The queue length grows linearly over time, which means the queue wait grows linearly too. The CPU might still have 15% headroom but the stage is functionally a bottleneck. We saw this in experiment D where the detector was at 85% but still caused some latency buildup in the broader pipeline.

**4. Why does the attack-surge profile stress the orchestrator more than a normal profile with the same event count?**

Because the attack_surge profile has a 60% attack probability compared to 12-15% in other profiles. The detector flags almost every event as suspicious, so almost every event becomes an alert that the orchestrator needs to process. In experiment D (sustained, 15% attack) the orchestrator saw ~7.67 alerts/s. In experiment E (attack_surge, 60% attack) it saw ~25.49 alerts/s — over three times more — even though both runs sent exactly 25 events/s. The detector does roughly the same amount of work in both cases, but the orchestrator does full XAI analysis on each alert, which is the expensive step.

**5. When is early filtering beneficial, and what security risk can overly aggressive filtering create?**

Early filtering is beneficial when it reduces the load on expensive downstream stages. In our pipeline, the detector is the first filter — it only forwards events with a risk score above the threshold to the orchestrator. This kept the orchestrator handling roughly 15% of events in normal conditions instead of 100%. Without this, the orchestrator would be overloaded even at baseline load.

The risk of overly aggressive filtering is that you start dropping real threats. If the threshold is set too high, a low-scoring attack that is actually dangerous will never reach the orchestrator for deeper analysis. In a real SOC this could mean a real intrusion goes undetected because an early automated check dismissed it.

**6. Is graceful degradation preferable to attempting full analysis of every event? Justify your answer.**

Yes, graceful degradation is the better approach. If the system tries to do full deep analysis on every event under heavy load, it risks falling so far behind that the queue grows unbounded, latency becomes unacceptably high, and eventually memory or storage is exhausted. With graceful degradation, the pipeline processes what it can at full quality and queues the rest. High-priority events (high risk score) can be handled first. This way the SOC team still gets useful output even during an attack surge.

The alternative — trying to process everything and failing — gives you nothing useful. A system that handles 70% of events correctly is more valuable than a system that attempts 100% and crashes.

**7. Which metric would you use to trigger backpressure, and why?**

Queue wait latency is the best metric for triggering backpressure. Utilization percentage is a lagging indicator — by the time it shows 100%, the queue is already growing. Queue wait, on the other hand, starts rising as soon as the queue begins to build up. When detector queue wait exceeds a threshold like 500ms, that is a clear signal that the ingress is saturated and the generator or upstream system should slow down or shed load. It is a direct measurement of the actual customer-facing impact (latency) rather than an internal resource metric.

---

## Submission Checklist

- [x] `lab2b_high_load_metrics.csv` — all five experiments, included in repository root of this lab
- [x] Throughput screenshots (experiments A–E)
- [x] Backlog screenshots (experiments C–E)
- [x] Latency decomposition screenshots
- [x] Measurement tables completed (all 5 experiments)
- [x] Bottleneck identified for each profile
- [x] Reflection answers
