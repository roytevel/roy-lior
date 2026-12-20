# Analyst review sample (Meta-AI)

`review_sample_isolation_forest.csv` has 30 test-day events scored by the Isolation Forest at the 1% false-alert budget:

| Outcome | Count | How chosen |
|---|---|---|
| `true_alert` | 10 | one per anomaly type and difficulty first, then at random |
| `false_alert` | 10 | one per profile first, then at random |
| `missed_attack` | 10 | one per anomaly type and difficulty first, then at random. **These events raised no alert** and are included on purpose |

`model_explanation` lists the three values that deviate most from the normal behavior of the user's profile in the training days. It describes the event. It is not an exact decomposition of the model's score, and the standard deviation of count features such as `failed_attempts` is small, so one extra failed login can look large.

The human columns (`explanation_reasonable`, `could_be_legitimate`, `extra_evidence_needed`, `analyst_decision`, `justification`, `attack_mapping`) are empty. The review is done by both group members in M6, using only the event values and the explanation, with the labels hidden first. The sample for the AutoEncoder is built the same way in M4.

Rebuild: `python src/evaluate.py` then `python src/review_sample.py` (seed 42).
