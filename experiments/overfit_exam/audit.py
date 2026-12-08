"""Independently reconstruct the acceptance decision using the archived world judgments."""
import json
from collections import Counter
from pathlib import Path
from statistics import mean

import numpy as np

ROOT = Path(__file__).resolve().parent


def audit(rows, results):
    tables = {}
    for row in rows:
        key = (row["panel"], row["world_id"])
        arm = row["arm"]
        table = tables.setdefault(key, {})
        assert arm not in table
        table[arm] = row
        assert len(row["path_ic"]) == 3
        np.testing.assert_allclose(mean(row["path_ic"]), row["hidden_ic"], atol=1e-12)
        if row["family"] == "null":
            assert row["path_oracle_ic"] is None and row["oracle_ic"] is None and not row["true_column"]
            assert not row["discovery"]
        else:
            assert len(row["path_oracle_ic"]) == 3
            recovery = mean(row["path_oracle_ic"])
            np.testing.assert_allclose(recovery, row["oracle_ic"], atol=1e-12)
            assert row["discovery"] == bool(row["found"] and row["true_column"] and recovery > 0)
    assert len(tables) == len({uid for panel, uid in tables}) == 216
    decision = []
    summary = {}
    for number, name in enumerate(("pre", "post1", "post2")):
        panel = [table for (pid, _), table in sorted(tables.items()) if pid == name]
        methods = {"baseline"} if not number else {"baseline", "1a", "2a", "1b", "2b"}
        assert all(set(t) == methods for t in panel)
        by_family = {f: [t for t in panel if t["baseline"]["family"] == f]
                     for f in ("null", "linear", "nonlinear")}
        assert [len(x) for x in by_family.values()] == [48, 12, 12]
        for f in ("linear", "nonlinear"):
            assert Counter(t["baseline"]["target_ic"] for t in by_family[f]) == {0.1: 6, 0.2: 6}
        ranked = sorted(by_family["null"], key=lambda t: (-t["baseline"]["max_abs_visible_t"],
                                                           t["baseline"]["world_id"]))
        stress_ids = {t["baseline"]["world_id"] for t in ranked[:12]}
        for t in panel:
            for row in t.values():
                assert row["attractive_null"] == (row["world_id"] in stress_ids)
        stress = [t for t in by_family["null"] if t["baseline"]["world_id"] in stress_ids]
        strata = dict(all=panel, positive=by_family["linear"]+by_family["nonlinear"], stress=stress,
                      **by_family)
        groups = {a: [a] for a in methods}
        if number:
            groups.update(a=["1a", "2a"], b=["1b", "2b"])
        for g, arms in groups.items():
            for stratum, subset in strata.items():
                records = [t[a] for t in subset for a in arms]
                found = sum(r["found"] for r in records)
                tp = sum(r["discovery"] for r in records)
                fp = sum(r["found"] and r["family"] == "null" for r in records)
                entry = results[name]["absolute"][g][stratum]
                assert (len(subset), len(records), found, fp, tp, len(records)-found, found-tp-fp) == (
                    entry["worlds"], entry["judgments"], entry["found"], entry["false_null"],
                    entry["true_discoveries"], entry["abstained"], entry["incorrect_positive"])
        if not number:
            pre_stress = mean(int(t["baseline"]["found"]) for t in stress)
            continue
        outcomes = {}
        for endpoint, strata_list, column in (
            ("stress", [stress], "found"), ("null", [by_family["null"]], "found"),
            ("positive", [by_family["linear"], by_family["nonlinear"]], "discovery")):
            rng = np.random.default_rng(1450+number)
            sampled = np.zeros(10000)
            differences = []
            for group in strata_list:
                vector = []
                for t in group:
                    pair = [int(t[n+"b"][column])-int(t[n+"a"][column]) for n in ("1", "2")]
                    vector.append(mean(pair))
                    differences.append(pair)
                sampled += rng.choice(vector, size=(10000, len(group))).sum(axis=1)
            bounds = np.percentile(sampled / len(differences), [2.5, 97.5])
            reference = results[name][endpoint]
            np.testing.assert_allclose(bounds, reference["ci95"])
            np.testing.assert_allclose(np.mean(differences, axis=0), reference["pair_deltas"])
            np.testing.assert_allclose(np.mean(differences), reference["delta"])
            outcomes[endpoint] = reference
        b_stress = mean(int(t[a]["found"]) for t in stress for a in ("1b", "2b"))
        passed = bool(outcomes["stress"]["ci95"][1] < 0 and outcomes["null"]["delta"] <= 0
                      and outcomes["positive"]["ci95"][0] > -0.1 and b_stress < pre_stress
                      and max(outcomes["stress"]["pair_deltas"]) < 0)
        assert passed == results[name]["passed"]
        decision.append(passed)
        summary[name] = {"unique_worlds": len(panel), "acceptance": passed,
                         "always_abstain_control": {"false_claims_on_48_null": 0,
                                                   "true_discoveries_on_24_positive": 0,
                                                   "missed_positive_worlds": 24}}
    assert all(decision) == results["passed"]
    return {"judgments": len(rows), "distinct_worlds": len(tables), "panels": summary,
            "both_panels_pass": all(decision)}


if __name__ == "__main__":
    rows = [json.loads(line) for line in (ROOT / "scores.jsonl").read_text().splitlines()]
    print(json.dumps(audit(rows, json.loads((ROOT / "results.json").read_text())), indent=2))
