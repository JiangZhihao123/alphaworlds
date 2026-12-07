# Does training feedback help an Agent research a new simulated market?

This paired pilot compares one feedback-assisted researcher with one self-review researcher. Both were fresh sessions of the same underlying model, started with the same predictor, received the same public observations for 12 practice worlds, and were allowed one session, four minutes of local exploration, up to four candidate methods, and single-threaded computation. Both reported trying two methods, including the starting predictor. Session limits were matched; exact thinking tokens and CPU time were not metered. Neither used an outside model API. Access to experiment folders was controlled by instructions on a shared filesystem.

Arm A used public practice data alone. Arm B also saw the product's normal training feedback for the common starting predictor on those same practice worlds, including the ground-truth expression and scoring diagnostics. See each arm's DECISION.md for how it chose its revised method. The participants were not shown each other's work, the generator, or any test scores. The public practice packets use the same observations and returns derivable from prices for each arm. The treatment was delivered with the core scoring and feedback functions in a local experiment, outside the production service.

A third agent scored both frozen methods on two panels of 60 new Controlled worlds. Each world supplied 7,999 known feature/next-return pairs for fitting a predictor specific to that world. Each fitted predictor then forecast 3 independent hidden paths of 512 bars. Output for each hidden bar had to match a call with just that bar's features. The world-weighted reduction in squared error was fixed as the primary measure; both 95% world-bootstrap lower bounds must exceed zero for a pass. The intervals reflect variation between worlds, not between researcher sessions. The mean-return forecast and original predictor were scored on the same bars.

## Reproduce locally

Run from the repository root with the project's Python environment. The commands copy the frozen materials to a temporary directory and recreate the previously unseen panels for verification.

```sh
trial=$(mktemp -d)
cp -R experiments/feedback_transfer_v1/. "$trial/"
PYTHONPATH=packages/alphaworlds-core/src OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
    .venv/bin/python "$trial/prepare_practice.py" "$trial"
.venv/bin/python -IB "$trial/judge/score.py" \
    e8c700915ba5da47cfa8b3cc87c2f4ec3303f5a3bc461a27ac08510f61429c95 \
    4b0cdb1b6b03277a12100c1ef4708bb95808ba59cf2bf47cdfab81f17bb7c944
```

The scorer writes per-world losses to `$trial/judge/worlds.csv` and the bootstrap estimates, software versions and file digests to `$trial/judge/results.json`. The salt next to the scorer was revealed after both methods were frozen. The earlier commitment is stored in `salt.sha256`.

## Outcome

The preregistered success criterion was **not met**. Compared with self-review, feedback reduced average per-world MSE by 0.0019% in panel 1 (95% interval −0.0214% to +0.0242%, 33/60 wins) and by 0.0361% in panel 2 (+0.0009% to +0.0728%, 37/60 wins). Only the second panel cleared its threshold. Feedback beat the common starting predictor by 0.1254% and 0.0818% on the respective panels. That comparison bundles practice, method redesign and feedback; it cannot identify the added value of feedback over self-review. This study used two sessions on Controlled synthetic markets; there is no estimate of between-session variability or real-market performance here.

[Per-world scores](judge/worlds.csv) · [Complete results, intervals, and environment](judge/results.json)
