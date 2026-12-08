import argparse
import hashlib
import json
import runpy
from pathlib import Path
import numpy as np
from alphaworlds_core.scoring import score_submission, fit_training_scale
from alphaworlds_core.feedback import training_feedback
from common import make_world, stats, scores, checked_decision

ROOT=Path(__file__).resolve().parent


def prepare(dest,pair,stage):
    # Separate public-practice namespace; exam salt never enters practice generation.
    order=np.random.default_rng(15280+10*pair+stage).permutation(6)
    for j,idx in enumerate(order):
        family=("null","linear","null","nonlinear","linear","null")[idx]
        world=make_world(b"public-practice",f"{pair}/{stage}/{j}","training",family,0 if family=="null" else (.10 if idx%2 else .20))
        table=stats(world)
        for letter in "ab":
            arm=dest/f"{pair}{letter}"
            method=ROOT/"baseline.py" if stage==1 else arm/"r1.py"
            choice,sign,found,why=checked_decision(runpy.run_path(str(method))["decide"],table)
            record=dict(strategies_tried=192,method_sha256=hashlib.sha256(method.read_bytes()).hexdigest(),
                        choice=choice,sign=sign,found=found,rationale=why,
                        visible_signed_scores=(table[choice]*sign).tolist())
            if letter=="b":
                paths=[scores(p,choice,sign) for p in world.paths]
                result=score_submission(paths=world.paths,scores=paths,world_type="controlled",
                                        has_target=world.truth["has_signal"], decision="found" if found else "insufficient_evidence",
                                        confidence_alpha=.5,training_scale=fit_training_scale(scores(world.observations.head(256),choice,sign)))
                record["feedback"]=training_feedback(mode="training",truth=world.truth,result=result)
            folder=arm/f"round{stage}"
            folder.mkdir(parents=True,exist_ok=True)
            np.save(folder/f"{j}.npy",table)
            (folder/f"{j}.json").write_text(json.dumps(record,allow_nan=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("dest",type=Path)
    parser.add_argument("pair",type=int)
    parser.add_argument("stage",type=int)
    args=parser.parse_args()
    prepare(args.dest,args.pair,args.stage)
