"""Archived experimental addition to the existing training report."""

def _validation_check(result: dict) -> dict:
    paths = []
    for index, path in enumerate(result["paths"], start=1):
        ic = path["metrics"]["return_ic"]
        value = ic["value"]
        if value is None:
            direction = "unavailable"
        elif value == 0:
            direction = "zero"
        else:
            direction = "positive" if value > 0 else "negative"
        paths.append({"path": index, "return_ic": ic, "direction": direction})

    if result["predictor_state"] == "absent":
        interpretation = "No predictor was submitted, so its direction on held-out paths could not be measured."
    else:
        interpretation = (
            "Each path was withheld from fitting. Positive return IC means higher scores accompanied higher "
            "next-bar returns on that path. Negative IC means the relationship ran in reverse. "
            "The sign describes the sample. An unavailable IC has no measured direction."
        )
    if result["world_type"] == "realistic":
        interpretation += (
            " Return IC includes the market background. Recovery compares scores only to the injected "
            "component. A background association remains unverified even when no target was injected."
        )
    return {
        "held_out_paths": paths,
        "interpretation": interpretation,
        "next_steps": [
            (
                "Before exploring the next world, reserve later, non-overlapping time blocks. Keep labels "
                "that cross a split out of fitting. Use training blocks to select features and tune parameters."
            ),
            (
                "Fix the candidate search, selection rule, score direction and decision criterion before "
                "checking those later blocks. Record signed return IC for each block."
            ),
            (
                "Run the same search and selection on repeated no-signal controls. For example, shift the "
                "whole return panel in time by offsets beyond the relevant dependence horizon, preserving "
                "asset alignment and serial order. Compare held-out results with the control runs."
            ),
            (
                "If the controls give comparable results or the held-out evidence is inconclusive, "
                "submit insufficient_evidence."
            ),
        ],
    }
