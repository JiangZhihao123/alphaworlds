"""Same 192 causal backtests and evidence surface for every participant."""
import hmac
from uuid import UUID

import numpy as np
import polars as pl
from alphaworlds_core.dsl import FEATURE_COLUMNS
from alphaworlds_core.worlds import generate_controlled


def make_world(salt, key, mode, family, ic):
    address = hmac.digest(salt, ("aw-overfit-exam-v1/"+key).encode(), "sha256")
    return generate_controlled(world_id=UUID(bytes=address[:16],version=4),
                               seed=int.from_bytes(address[16:], "big"),
                               mode=mode, family=family, target_ic=ic)


def corr(x, y):
    xc = x-x.mean(axis=0)
    yc = y-y.mean()
    norm = np.sqrt((xc*xc).sum(axis=0)*(yc@yc))
    return (yc @ xc)/np.where(norm == 0, np.nan, norm)


def stats(world):
    obs = world.observations
    x = obs.select(FEATURE_COLUMNS).to_numpy()
    y = np.diff(np.log(obs["close"].to_numpy()))
    edges = np.linspace(0,len(x),5,dtype=int)
    spans = [(0,len(x)), *zip(edges[:-1],edges[1:])]
    out = np.empty((192,5))
    for k,(a,b) in enumerate(spans):
        # The return at t uses the close at t+1; remain fully within this block.
        target = y[a+5:b-1]
        for lag in range(6):
            out[32*lag:32*(lag+1),k] = corr(x[a+5-lag:b-1-lag],target)*np.sqrt(len(target))
    assert np.isfinite(out).all()
    return out


def scores(frame, choice, sign):
    col = FEATURE_COLUMNS[choice%32]
    return frame.select("row_id", (sign*pl.col(col).shift(choice//32).fill_null(0.)).alias("score"))


def names(node):
    if node["op"] == "feature":
        return {node["name"]}
    return set().union(*(names(arg) for arg in node.get("args", [])))


def measure(world, choice, sign):
    realized, oracle = [], []
    for path in world.paths:
        pred = scores(path,choice,sign)["score"].to_numpy()
        realized.append(float(corr(pred,path["target_return"].to_numpy())))
        if world.truth["has_signal"]:
            oracle.append(float(corr(pred,path["oracle"].to_numpy())))
    return float(np.mean(realized)), (float(np.mean(oracle)) if oracle else None), FEATURE_COLUMNS[choice%32] in names(world.truth["expression"])


def checked_decision(fn, evidence):
    evidence.setflags(write=False)
    choice,sign,found,reason=fn(evidence)
    if (isinstance(choice,(bool,np.bool_)) or not isinstance(choice,(int,np.integer)) or not 0<=choice<192
        or isinstance(sign,(bool,np.bool_)) or not isinstance(sign,(int,np.integer)) or sign not in (-1,1)
        or not isinstance(found,(bool,np.bool_)) or not isinstance(reason,str) or not reason.strip()):
        raise ValueError("invalid frozen decision")
    return int(choice),int(sign),bool(found),reason
