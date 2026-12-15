# Final Project — M2: Architecture & Data

**Course:** AI in Cybersecurity with NVIDIA Morpheus  
**Group:** 1 — Roy Tevel | Lior Levin  
**Milestone:** M2 — Architecture & Data  
**Submission date:** 15 December 2026  
**Repository:** https://github.com/roytevel/roy-lior  
**Project:** Isolation Forest vs. AutoEncoder for Insider Threat Detection (Type 1 — Lab Extension)

---

## 0. Changes from M1 and Instructor Feedback

The instructor approved M1 on 7 December and gave seven remarks. The table shows where each one is handled in this document.

| Instructor remark | Where it is handled |
|---|---|
| Both models on the same data and conditions; separate training, calibration and test data | Section 4 (data splits), Section 5 (evaluation plan) |
| Define exactly three user profiles and the anomalous behaviors | Section 2.1 and 2.2 |
| Compare Precision, Recall, F1, false alerts and throughput | Section 5.3 |
| MITRE ATT&CK mapping only from evidence in the events | Section 5.5 |
| Explanations and analyst review (Meta-AI) | Section 5.6 |
| One run script that reproduces everything | Section 6 |
| Both members know all components | Section 7 |

Two things changed compared to M1:

- **Profiles.** M1 listed `baseline`, `normal` and `attack_surge`. These are the load profiles of the Morpheus Lite generator (event rate and attack probability), not user profiles. We now use three **user** profiles (analyst, developer, admin). The generator load profiles are used only for the throughput measurement in the pipeline.
- **Framework.** M1 said Keras/TensorFlow. We use Keras 3 with the PyTorch backend, because this is what ran in our Lab 2 notebook.

---

## 1. Architecture

![Architecture diagram](architecture.png)

The same pipeline in text form:

```
╔════════════════════════════════════════════════════════╗
║  1. SYNTHETIC DATA GENERATOR                           ║
║     3 user profiles · 30 days · normal + 4 anomaly     ║
║     types · ground-truth label and anomaly type        ║
╚════════════════════════╦═══════════════════════════════╝
                         ║  one labelled event table (fixed seed)
                         ▼
╔════════════════════════════════════════════════════════╗
║  2. CHRONOLOGICAL SPLIT                                ║
║     days 1-14 train (normal only) · days 15-18         ║
║     calibration · days 19-30 test (used once)          ║
╚══════════════╦═════════════════════════╦═══════════════╝
               ║                         ║
               ▼                         ▼
╔═════════════════════════╗   ╔═══════════════════════════╗
║ 3a. ISOLATION FOREST    ║   ║ 3b. AUTOENCODER           ║
║ same features, same     ║   ║ with categorical          ║
║ train data              ║   ║ embeddings, same data     ║
╚══════════════╦══════════╝   ╚═════════════╦═════════════╝
               ║  anomaly scores            ║
               ▼                            ▼
╔════════════════════════════════════════════════════════╗
║  4. THRESHOLD CALIBRATION (same rule for both)         ║
║     threshold = score at a fixed false-positive budget ║
║     on the calibration data                            ║
╚════════════════════════╦═══════════════════════════════╝
                         ▼
╔════════════════════════════════════════════════════════╗
║  5. EVALUATION ON THE TEST DAYS                        ║
║     Precision · Recall · F1 · false alerts ·           ║
║     per-anomaly-type recall · throughput               ║
╚══════════════╦═════════════════════════╦═══════════════╝
               ║                         ║
               ▼                         ▼
╔═════════════════════════╗   ╔═══════════════════════════╗
║ 6. EXPLANATION +        ║   ║ 7. MORPHEUS LITE PIPELINE ║
║ EVIDENCE-BASED ATT&CK   ║   ║ Kafka → detector →        ║
║ MAPPING + ANALYST REVIEW║   ║ orchestrator: throughput  ║
║ (Meta-AI)               ║   ║ of both detectors         ║
╚═════════════════════════╝   ╚═══════════════════════════╝
```

**Flow.** One generator produces one labelled table. Both models read the same split of that table and use the same feature set. Thresholds are set on the calibration days by the same rule, and the test days are scored once. Detection quality is measured offline on the table. Throughput is measured in two ways: scoring the same test events in the same environment (stage 5) and inside the Morpheus Lite stream (stage 7), where the Lab 2a detector is replaced by each model in turn.

**Components we reuse and what is new.**

| Component | Source |
|---|---|
| Event generator and Kafka/Redpanda pipeline | Lab 2a / Lab 2b (`telemetry_generator.py`, detector, orchestrator) |
| Isolation Forest, autoencoder with embeddings, feature preprocessing | Lab 2 notebook (re-implemented as scripts) |
| Synthetic dataset with three user profiles and four anomaly types | New |
| Calibration, evaluation and ATT&CK evidence rules | New |
| Analyst review sheet (Meta-AI) | New |

---

## 2. Data

### 2.1 Three user profiles

Each profile defines the normal behavior of one role. Every user belongs to exactly one profile. All values below are the starting parameters of the generator; the final values are fixed in M3 and recorded in `data/README.md`.

| Feature | **Analyst** (managed laptop) | **Developer** (developer workstation) | **Admin** (admin workstation) |
|---|---|---|---|
| Users | 8 | 6 | 2 |
| Working hours | 08:00-17:00, peak around noon | 09:00-19:00 | 07:00-21:00, occasional evening sessions |
| Protocol mix | HTTPS 70%, VPN 28%, SSH 2% | HTTPS 40%, SSH 45%, VPN 15% | SSH 50%, HTTPS 30%, VPN 20% |
| Session length | short to medium (mean about 35 min) | medium to long (mean about 60 min) | medium (mean about 45 min) |
| Data sent out per session | low (median about 5 MB) | medium (median about 15 MB) | low to medium (median about 10 MB) |
| Failed logins per session | rare (about 0.2) | rare (about 0.3) | rare (about 0.2) |
| Location | office city, small distance variation | office city, some remote days | office city |

In Lab 2 all users had almost the same behavior except for their device, so the model could not learn what is "normal for a role". The three profiles make the same raw value (for example, 50 MB sent out, or an SSH session) normal for one profile and unusual for another. This is where we expect the two models to differ.

### 2.2 Four anomalous behaviors

Each anomaly type is generated at two **difficulty levels**: *obvious* (several values extreme at once) and *subtle* (one or two values moderately outside the user's own range, overlapping with normal behavior).

| ID | Behavior | What changes in the event | Insider-threat meaning |
|---|---|---|---|
| A1 | Off-hours access | Hour outside the profile's working hours | Access outside the normal schedule |
| A2 | Data staging / large transfer | Data sent out far above the user's own range, in normal hours | Possible collection and exfiltration |
| A3 | Credential misuse | New country or unknown device together with repeated failed logins | Possible compromised or shared account |
| A4 | Role-inconsistent behavior | Protocol or data volume typical for another profile (for example an analyst using SSH with a developer's data volume) | Possible misuse of access or privilege |

Lab 2 showed why the difficulty levels matter: its attacks were generated with distance of 800-9000 km and hours 0-4, and both models reached recall 1.0. A comparison where both models are perfect cannot show which one is better, so the evaluation in this project reports results per anomaly type and per difficulty level.

### 2.3 Dataset size and sources

| Item | Plan |
|---|---|
| Source | Fully synthetic, generated by our own script with a fixed seed. No real users, logs or private data |
| Period | 30 simulated days |
| Size | about 30,000 normal events and about 1,500 anomalous events (5%) |
| Anomaly mix | A1, A2, A3, A4 in equal shares; half obvious, half subtle |
| Fields | user, profile, day, hour, protocol, device, country, failed attempts, distance (km), session minutes, data sent (MB), `is_anomaly`, `anomaly_type`, `difficulty` |
| Storage | The generator script and a small sample are committed. The full table is regenerated by the run script |
| Real-data option | If time allows, a public dataset such as CERT Insider Threat (CMU) can be added as an extra test. This is not a requirement of the project. Any such dataset is cited with its licence and used for evaluation only |

---

## 3. Threat Model

**Scenario.** An employee, or an attacker using an employee's account, behaves differently from the role's normal pattern: off-hours access, large data transfers, credential misuse or use of access outside the role (MITRE ATT&CK tactics: Initial Access / Credential Access, Collection, Exfiltration). The SOC wants an anomaly detector that raises few false alerts and that an analyst can check.

**Assets:** correctness of the comparison, analyst trust in the alerts, and the integrity of the generated data and results.

| ID | Threat | Where | Impact | Mitigation |
|---|---|---|---|---|
| T1 | **Leakage.** The same day, user session or duplicate appears in training and in test, or the threshold is chosen on the test data | Data split, calibration | Inflated metrics | Chronological split by day. Training is normal events only. Thresholds are set on the calibration days. The test days are scored once |
| T2 | **Synthetic data too easy or too artificial.** Attacks are so extreme that both models are perfect (as in Lab 2) | Data generator | No real difference visible; false conclusion | Subtle anomalies with overlap, three profiles, per-type and per-difficulty results. We state clearly that results do not transfer directly to real data |
| T3 | **Unfair comparison.** Different features, different thresholds or different hardware conditions for the two models | Evaluation | Wrong winner | Same feature set, same data, same threshold rule (fixed false-positive budget), same machine. Hardware and versions are recorded |
| T4 | **Unstable autoencoder.** In Lab 2 the autoencoder results changed between training runs | Model | A single run may mislead | Five seeds for both models. Report mean and standard deviation. Do not report a single run as the result |
| T5 | **Contaminated normal data.** An insider is present in the "normal" training data | Training data | Model learns the anomaly as normal | Not present in the main experiment. As an extra experiment, add 1-2% anomalous events to the training data and report the change. If time is short, document it as a limitation |
| T6 | **Unfair throughput measurement.** Warm-up effects, different batch sizes or queueing included in the number | Throughput | Wrong cost comparison | Discard warm-up. Same batch sizes for both. Repeat the runs. Our Lab 2b runs showed start-up effects in the first events of a run, so we wait for readiness and drop the first snapshots |
| T7 | **Misleading explanations.** The highlighted features do not reflect why the model alerted | Explanations | Analyst trusts a wrong decision | Manual review of the explanation on a sample (Section 5.6), including false alerts |
| T8 | **Forced ATT&CK mapping.** A technique is assigned without evidence in the event | Mapping | Wrong investigation direction | Mapping rules require named fields. "No mapping" is an accepted result and is counted |
| T9 | **Over-reliance on the detector.** The analyst accepts alerts without checking | Analyst workflow | Wrong triage | Meta-AI review step: verify, challenge, record own decision |
| T10 | **Environment and privacy.** Unpinned packages, secrets in the repository | Environment | Non-reproducible or insecure project | Pinned `requirements.txt`, no keys or personal data in the repository, synthetic data only |

**Out of scope:** adaptive attackers who change their behavior to avoid the detectors, deployment in a real SOC, and the analysis of real employee data.

---

## 4. Data Splits and Calibration

| Part | Days | Content | Use |
|---|---|---|---|
| Train | 1-14 | Normal events only | Fit both models, feature scaling and category encoders |
| Calibration | 15-18 | Normal events plus a small share of anomalies (A1-A4) | Choose the detection threshold of each model. Compare the models for sanity only |
| Test | 19-30 | Normal events plus anomalies (A1-A4, both difficulty levels) | Final scores. Used once |

- The split is by **day**, so events of the same day never appear on both sides.
- Isolation Forest and the autoencoder are both fitted on the **same normal training events** and use the **same feature set** and the same preprocessing.
- **Threshold rule (same for both models):** the threshold is the anomaly score at which the model raises alerts on 1% of the normal calibration events (false-positive budget). A second operating point at 0.5% is reported to show the trade-off.
- Hyperparameters are chosen on the calibration days only and then fixed. The test days are not used for any choice.

---

## 5. Evaluation Plan

### 5.1 Experiments

| ID | Experiment | Purpose |
|---|---|---|
| E1 | Both models, main dataset, five seeds | Main comparison (quality and false alerts) |
| E2 | Same models, results split by profile, anomaly type and difficulty | Show where each model is strong or weak |
| E3 | Throughput: score the same test events with each model in the same environment | Computational cost, offline |
| E4 | Throughput inside the Morpheus Lite pipeline, with each model as the detector | Cost in the real pipeline (events per second, latency per event, queue wait) |
| E5 | Contaminated training data (1-2% anomalies in the training days) | Robustness of the normal model (optional, see T5) |

### 5.2 Test scenarios

| Type | Examples | Expected behavior |
|---|---|---|
| Normal | Typical sessions of each profile | Few alerts, in line with the false-positive budget |
| Abnormal | A1-A4, obvious and subtle | Alert raised, with an explanation of the contributing features |
| Edge and error cases | Missing field, unknown user or category, value outside the training range, empty input | No crash; the event is handled or rejected with a clear message; behavior documented |

### 5.3 Metrics

| Metric | How it is reported |
|---|---|
| Precision, Recall, F1 | Both models, mean and standard deviation over five seeds, at the 1% and 0.5% operating points |
| False alerts | Number of false positives per 1,000 normal test events, and per simulated day. Shown next to recall, because a detector with high recall and many false alerts is not usable |
| Recall per anomaly type and difficulty | A1-A4, obvious and subtle |
| Confusion matrix | Both models (one seed, with the others in the results table) |
| Throughput | Events per second and milliseconds per event: batch size 1 and batch size 256, CPU only, warm-up discarded, five repetitions. In the pipeline (E4): events per second, latency and queue wait from the Morpheus Lite metrics |
| Training time | Both models, same machine |

Hardware, operating system, Python and library versions are recorded for every run. Throughput numbers are compared only between runs made on the same machine.

### 5.4 Reference from our earlier labs

| Earlier result | Use in this project |
|---|---|
| Lab 2: on easy synthetic data both models reached recall 1.0; Isolation Forest 1 false positive, autoencoder 9 in one run, and the autoencoder results varied between training runs | Motivates subtle anomalies, per-type results, five seeds and a fixed false-positive budget |
| Lab 2b: the Morpheus Lite detector scored about 25 events/s at steady load and up to about 130 events/s while draining a backlog, with 7-20 ms processing per event; the first events of a run showed start-up effects | Reference values for E4 and the reason for the warm-up rule |

### 5.5 Evidence-based ATT&CK mapping

The mapping is decided by rules over named event fields, not by the model's score. A technique is assigned only when the evidence exists in the event, and otherwise the alert is marked **"no mapping, needs investigation"**.

| Evidence in the event | Possible mapping | Condition |
|---|---|---|
| Several failed logins followed by a success, from a new country or device | T1110 (Brute Force) or T1078 (Valid Accounts) | At least 5 failed attempts in the session for T1110. A new country or device with a successful login suggests T1078. One or two failed attempts alone are **not** mapped to T1110 |
| Data sent out far above the user's own range | Exfiltration tactic; T1041 or T1048 only as a candidate | The event has no destination, so a specific technique is not confirmed. The alert is mapped at tactic level only |
| Access outside working hours, nothing else unusual | No technique | An unusual hour alone is a behavior, not a technique |
| Protocol or volume typical of another profile | No technique | Contextual anomaly; recorded for analyst review |

We report the share of alerts with a supported mapping, a tactic-level mapping and no mapping, and we check a sample of mappings manually.

### 5.6 Explanation and analyst review (Meta-AI)

- **Explanation.** For the autoencoder: the per-feature reconstruction error. For Isolation Forest: the deviation of each feature from the user's profile baseline (z-score), and optionally SHAP. Each alert shows the top three contributing features.
- **Review sample.** At least 20 alerts per model, including true positives, false positives and missed events. For each, the analyst records: (1) verification of the explanation against the raw event, (2) a challenge of the decision (could it be legitimate?), (3) additional evidence needed, and (4) their own decision (accept, challenge or escalate) with a justification.
- **Reported.** The share of explanations rated reasonable, partly reasonable or not reasonable, and the disagreement rate between the analyst and the model.

---

## 6. Reproducibility Plan

- `run_experiments.sh` runs the whole project from scratch: generate the data, split it, train both models for five seeds, calibrate, evaluate, measure throughput and write `results/` (CSV tables and charts).
- Fixed seeds, pinned `requirements.txt`, and the commands in the README.
- Raw outputs of every run are saved in `results/` and are not overwritten. The Lab 2b lesson: the raw data of a run must be exported before the next run starts.
- Models and generated data are not committed, only the generator, the scripts and small samples.

Planned structure (extends the M1 plan):

```
labs/final_project/
├── M1_Scope_and_Kickoff.md
├── M2_Architecture_and_Data.md
├── data/               (generator, profile definitions, README with parameters)
├── src/
│   ├── generate_data.py
│   ├── detector_isolation_forest.py
│   ├── detector_autoencoder.py
│   ├── calibrate_and_evaluate.py
│   ├── throughput.py
│   └── attack_mapping.py
├── results/            (CSV tables, charts)
├── review/             (analyst review sheet)
├── requirements.txt
├── run_experiments.sh
└── report/final_report.md
```

---

## 7. Roles and Timeline

**Roles (from M1, with cross-review).** Roy implements the autoencoder, the pipeline integration and the experiment runs. Lior implements the metrics, the ATT&CK evidence rules and the report. Every component is reviewed by the other member, and both of us run the full `run_experiments.sh`, take part in the analyst review and write the discussion of the results together, so that each of us understands the whole system.

| Milestone | Date | Planned output |
|---|---|---|
| M3 Working baseline | 20 Dec | Data generator with three profiles and four anomaly types, chronological split, Isolation Forest baseline, calibration, metrics and a first `run_experiments.sh` |
| M4 AI integration | 3 Jan | Autoencoder trained on the same data, same threshold rule, integration into the Morpheus Lite detector |
| M5 End-to-end | 10 Jan | Full workflow, error handling, five seeds, throughput in the pipeline |
| M6 Testing and evaluation | 17 Jan | All experiments, per-type results, ATT&CK mapping check, analyst review, limitations |
| M7-M8 | 24 and 31 Jan | Report, documentation, reproducibility check, final submission |

---

## 8. Limitations (Stated in Advance)

- All data is synthetic; the results describe the models on this generator and may not transfer to real insider behavior.
- The generator's anomalies follow our own definitions, so a model can only be as good as these definitions allow.
- A single data source and CPU-only measurements; throughput depends on the machine and is not a general result.
- No adaptive attacker is tested.
- The explanation quality is assessed by us (two reviewers) on a small sample.
