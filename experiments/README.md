# Offline experiments

The commands below regenerate scores for the archived methods on Controlled synthetic worlds. Run them from the repository root after `uv sync --locked` with Python 3.12. The v1 commands write to a temporary directory. The other commands overwrite result files in their study directories.

## `feedback_transfer_v1`

Compared ground-truth training feedback with self-review using current-row features on held-out paths. Relative mean squared error (MSE) fell by 0.0019% and 0.0361% across the two panels. Only panel 2 cleared the preregistered threshold. [Study report](feedback_transfer_v1/README.md) · [Results](feedback_transfer_v1/judge/results.json)

```sh
trial=$(mktemp -d)
cp -R experiments/feedback_transfer_v1/. "$trial/"
PYTHONPATH=packages/alphaworlds-core/src OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
    .venv/bin/python "$trial/prepare_practice.py" "$trial"
.venv/bin/python -IB "$trial/judge/score.py" \
    e8c700915ba5da47cfa8b3cc87c2f4ec3303f5a3bc461a27ac08510f61429c95 \
    4b0cdb1b6b03277a12100c1ef4708bb95808ba59cf2bf47cdfab81f17bb7c944
```

## `feedback_transfer_v2`

Compared the same feedback conditions with full feature history and three researcher pairs. Feature-identification F1 rose in both panels (0.384 to 0.451 and 0.304 to 0.414). Panel 1 missed the MSE threshold and false positives rose from 0/30 to 2/30, so neither preregistered success criterion was met. [Study report](feedback_transfer_v2/README.md) · [Results](feedback_transfer_v2/results.json)

```sh
PYTHONPATH=packages/alphaworlds-core/src .venv/bin/python experiments/feedback_transfer_v2/score.py
```

## `feedback_validation_v3`

Tested whether adding per-path directional checks and validation hints to existing training feedback reduces false positives. False positives rose from 0 to 2 in panel 1 and held at 4 in panel 2, out of 120 decisions per arm in each panel. Neither panel met the preregistered improvement requirement. [Study report](feedback_validation_v3/README.md) · [Results](feedback_validation_v3/results.json)

```sh
PYTHONPATH=packages/alphaworlds-core/src .venv/bin/python experiments/feedback_validation_v3/score.py \
    --salt experiments/feedback_validation_v3/salt
```

## `overfit_exam`

Tested whether ground-truth feedback improves on ordinary review when researchers choose among 192 backtested strategies. Both review arms recorded 0/96 false positives per researcher, down from 35/96 for the baseline. Both found 0/24 nonlinear signals and the feedback arm showed no incremental benefit on the preregistered criteria. [Study report](overfit_exam/README.md) · [Results](overfit_exam/results.json)

```sh
PYTHONPATH=packages/alphaworlds-core/src .venv/bin/python experiments/overfit_exam/score.py \
    --salt experiments/overfit_exam/salt
```

## `weak_lag_probe`

Added a lag search to abstentions from the three frozen v3 control methods. Decisions identifying at least one true driver rose from 28/120 to 41/120 and from 31/120 to 38/120 on weak-signal worlds. Each panel added three false positives and failed the exploratory retention criterion. [Protocol and results](weak_lag_probe/protocol.md) · [Per-world scores](weak_lag_probe/scores.csv)

```sh
PYTHONPATH=packages/alphaworlds-core/src .venv/bin/python experiments/weak_lag_probe/probe.py
```
