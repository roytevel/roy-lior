#!/usr/bin/env bash
# Reproduce the M3 baseline from scratch: data -> hyperparameter choice (calibration days)
# -> evaluation on the test days -> review sample -> tests.
# Usage:  ./run_experiments.sh                (creates .venv and installs requirements.txt)
#         PYTHON=python3 SKIP_INSTALL=1 ./run_experiments.sh   (use an existing environment)
set -euo pipefail
cd "$(dirname "$0")"

if [ -z "${SKIP_INSTALL:-}" ]; then
  [ -d .venv ] || python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
  PYTHON=.venv/bin/python
fi
PYTHON="${PYTHON:-python3}"
export PYTHONPATH=src

echo "== 1. generate data (seed 42)"
"$PYTHON" src/generate_data.py --seed 42
echo "== 2. choose Isolation Forest hyperparameters on the calibration days"
"$PYTHON" src/tune_isolation_forest.py
echo "== 3. evaluate on the test days"
"$PYTHON" src/evaluate.py
echo "== 4. build the analyst review sample (includes missed events)"
"$PYTHON" src/review_sample.py > /dev/null
echo "== 5. tests"
"$PYTHON" -m pytest -q tests
echo "Done. Results are in results/ and review/."
