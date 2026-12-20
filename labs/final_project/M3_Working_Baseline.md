# Final Project — M3: Working Baseline

**Course:** AI in Cybersecurity with NVIDIA Morpheus  
**Group:** 1 — Roy Tevel | Lior Levin  
**Milestone:** M3 — Working Baseline  
**Submission date:** 20 December 2026  
**Repository:** https://github.com/roytevel/roy-lior  
**Project:** Isolation Forest vs. AutoEncoder for Insider Threat Detection (Type 1 — Lab Extension)

---

## 0. Instructor Feedback on M2 and What Changed

The feedback on M2 was: *"M3: implement baseline; define exact labeling and include missed events in review sample."*

| Feedback | Where it is answered |
|---|---|
| Implement the baseline | Isolation Forest, sections 3–5, runs with one command |
| Define exact labeling | `data/README.md` and section 2 |
| Include missed events in the review sample | Section 6: 10 of 30 events are missed attacks |

M3 covers the **Isolation Forest only**. The AutoEncoder and the Morpheus Lite integration are M4. The 5-seed runs and throughput are M5.

---

## 1. How to Run

```bash
cd labs/final_project
./run_experiments.sh
```

The script creates a virtual environment, installs `requirements.txt`, and runs: data generation (seed 42), hyperparameter choice on the calibration days, evaluation on the test days, the review sample, and 17 tests. Results are written to `results/` and `review/`.

Inputs and outputs, as required for M3:

| | File |
|---|---|
| Sample input | `data/sample_events.csv` (40 events) |
| Full input (generated) | `data/events.csv` (31,553 events, not committed) |
| Sample output | `results/if_scores_test.csv` (score and alert for every test event) |
| Metrics | `results/if_summary_test.csv`, `if_recall_by_type_test.csv`, `if_recall_by_profile_test.csv` |
| Chart | `results/if_recall_by_type_test.png` |
| Review sample | `review/review_sample_isolation_forest.csv` |

I ran the whole pipeline from scratch (all generated files deleted first) and all 17 tests passed. The path that creates a new virtual environment and installs from the internet is written but was not run on a clean machine; the run used an existing environment (`SKIP_INSTALL=1`).

---

## 2. Data and Exact Labeling

The data is synthetic (no real users or logs): 16 users in three profiles (8 Analyst, 6 Developer, 2 Admin), 30 days, 31,553 events.

**Labeling rule.** The label is set when the event is created, never by a model. `is_anomaly = 1` only for events generated as one of four anomaly types, each at two difficulty levels. A label means "generated as an anomaly", not "looks unusual". The full parameters, ranges and sizes are in `data/README.md`.

| Type | Obvious | Subtle |
|---|---|---|
| A1 Off-hours access | Hour 23 or 0–4 | 1–2 hours outside the profile's range |
| A2 Large data transfer | 12–30 times the profile median | 3.5–6 times the median |
| A3 Credential misuse | Far country, unknown device, 6–15 failed logins | Exactly one of: nearby country or unusual device, 2–4 failed logins |
| A4 Role-inconsistent | Another role's device, rare protocol, 4–8 times the volume | Only the device belongs to another role |

**Split by day** (no day appears on two sides):

| Split | Days | Normal | Anomalies |
|---|---|---|---|
| Train | 1–14 | 13,929 | 0 |
| Calibration | 15–18 | 4,014 | 354 |
| Test | 19–30 | 12,110 | 1,146 |

Anomalies are 4.8% of all events but 8.5% of the events on days 15–30, because they occur only on those days.

**Known overlap with normal behavior (intentional).** Some subtle anomalies cannot be separated from normal behavior: 2.6% of normal events have 2 or more failed logins, and the low end of subtle A2 (3.5–4.3 times the median) lies within the top 1% of normal transfers. A perfect score is therefore not expected.

---

## 3. Features

16 features, built in `src/features.py` and shared by both models: log of distance, session length and bytes out; failed attempts; the hour as sine and cosine; one-hot protocol, device, country and profile. The scaler and encoders are fitted on the training days only. A category not seen in training becomes an all-zero block. Event id, user, day, split and the three labels are never features.

---

## 4. Model and Threshold

**Model.** scikit-learn Isolation Forest, 200 trees, fitted on the normal training events only. The model's own contamination setting is not used.

**Hyperparameters.** The default settings (each tree sees 256 events) found only 8.5% of the calibration anomalies. I compared 8 combinations of `max_samples` and `max_features` using average precision on the **calibration days only** (`results/if_hyperparameter_grid_calibration.csv`) and chose "each tree sees all training events" (average precision 0.57, against 0.26 for the default). The test days were not used for this choice.

**Threshold rule (the same rule will be used for the AutoEncoder).** The threshold is the score at which 1% of the normal events of the calibration days raise an alert; a second point uses 0.5%. The labels of anomalies are not used to set it.

---

## 5. Results on the Test Days (days 19–30, 13,256 events, 1,146 anomalies)

The test days were scored once, with the thresholds fixed on the calibration days. Nothing was changed after seeing these numbers. All values come from one run with seed 42; the 5-seed variation is part of M5.

| False-alert budget | Precision | Recall | F1 | False alerts per 1,000 normal events | False alerts per day |
|---|---|---|---|---|---|
| 1% (main) | 0.79 | 0.32 | 0.46 | 8.2 | 8.3 |
| 0.5% | 0.88 | 0.24 | 0.37 | 3.1 | 3.1 |

Average precision is 0.61 and ROC AUC is 0.92. The realised false-alert rate on the test days (0.82%) is below the 1% budget, so the calibration held on days it had not seen.

**Recall by type and difficulty (1% budget):**

| Type | Obvious | Subtle |
|---|---|---|
| A1 Off-hours | 0.13 | 0.16 |
| A2 Large transfer | 0.19 | 0.06 |
| A3 Credential misuse | **1.00** | 0.74 |
| A4 Role-inconsistent | 0.30 | **0.01** |

**Recall by profile (1% budget):** Admin 0.58, Analyst 0.28, Developer 0.28.

**What the results show.**
- The ROC AUC is high (0.92) while recall at 1% false alerts is low (0.32). The model ranks most anomalies above normal events, but not far enough above to cross a threshold that allows only 1% false alerts.
- The model detects events in which several features deviate together (A3). It misses events in which one feature deviates, even strongly: off-hours at 3 a.m. is found in only 13% of cases, and a transfer 20 times the median in 19%. A plausible reason is that each tree isolates events using random splits over 16 features, so one deviating feature moves the score little. I did not test this explanation.
- A4 subtle is almost invisible (1 of 149). Only the device differs, and that device is a normal device of another role, so it is detectable only through the combination of device and profile.
- Admin has the highest recall, likely because there are only two admin users with more variable behavior. This was not tested.

These weak points are what the M4 AutoEncoder is compared against. If the AutoEncoder is better, the report must say where and by how much; if it is not, that is also a result.

---

## 6. Analyst Review Sample (includes missed events)

`review/review_sample_isolation_forest.csv` has 30 test-day events at the 1% budget: **10 true alerts, 10 false alerts and 10 missed attacks** (events with no alert). Each group is chosen with seed 42, covering different types and difficulties or profiles first.

Each event has a plain explanation: the three values that deviate most from the normal behavior of its profile in the training days, for example "failed_attempts=13 (+22.8 sd), distance_km=4575 (+7.3 sd), device=unknown (never seen in this profile's normal events)". Limitations: this describes the event and is not an exact decomposition of the model's score, and count features such as failed logins look inflated because their standard deviation is small.

Examples from the sample:
- **True alert:** developer, A3 obvious, 13 failed logins, 4,575 km away, unknown device.
- **False alert:** analyst, normal event, uses SSH (2% of analyst events) at 16:00. The model alerts because of a rare protocol, which is a reasonable alert on a legitimate event.
- **Missed attack:** analyst, A2 obvious, 130 MB sent out (+7.5 sd) during working hours; score 0.57, below the threshold of 0.61.

The review columns (explanation reasonable, could be legitimate, decision, justification, ATT&CK mapping) are empty. The review itself is done by both of us in M6, with the labels hidden, so the sample is not a finished analyst review yet.

---

## 7. Limitations

- Synthetic data. The anomalies are defined by us, so the results show how the models handle these four definitions, not real insider threats.
- One seed, one split. No confidence intervals yet.
- Hyperparameters were tuned on 8 combinations only, using 354 calibration anomalies.
- The explanations in the review sample describe events and are not the model's reasoning.
- Not yet done: AutoEncoder, Morpheus Lite integration, 5 seeds, throughput, completed analyst review, ATT&CK mapping.

---

## 8. Next Steps

| Milestone | Date | Work |
|---|---|---|
| M4 | 3 Jan | AutoEncoder on the same features, split and threshold rule; Morpheus Lite integration |
| M5 | 10 Jan | End-to-end run, 5 seeds, throughput |
| M6 | 17 Jan | Compare both models, analyst review of both samples, evidence-based ATT&CK mapping |
