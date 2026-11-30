import json
from pathlib import Path
from unittest.mock import patch
from collections import Counter
from tools.panel_selector import evaluator as ev
from tools.panel_selector.replay import atomic
from tools.panel_selector.validation import FIXTURES
run=Path("data/experiments/panel_selector/shadow-01")
report=json.loads((run/"validation_pool.json").read_text())
cfg=ev.load_config()
original=ev.relation
def metrics(s,p):
    return {**original(s,p),"width":s[2]-s[0],"height":s[3]-s[1]}
def edge_kind(m,px,frac):
    bad=[i for i,d in enumerate(m["offsets"]) if abs(d)>max(px,frac*(m["width"] if i%2==0 else m["height"]))]
    if not bad:return None
    signs={m["offsets"][i]*(1 if i<2 else -1)>0 for i in bad}
    if len(signs)==1:return "too_small" if True in signs else "too_big"
    return "shifted" if m["offsets"][:2]==m["offsets"][2:] else "both"
guard={}
for id_ in ("09","10","11","12"):
    n,s=FIXTURES[id_]
    f=run/f"chapters/Absolute Regression/Episode {n}/candidates.jsonl"
    final=json.loads(f.read_text().splitlines()[-1])["boxes"]
    m=max((metrics(s,p) for p in final),key=lambda m:m["iou"])
    guard[id_]=[m["iou"],edge_kind(m,12,.03)]
assert all(x[1] for x in guard.values()),guard
out={}
for name,px,frac in [("strict",0,0),("relaxed",12,.03),("loose",25,.06)]:
    sums=Counter(); chapters={}
    for path,c in report["chapters"].items():
        if name=="strict":res=c
        else:
            with patch.object(ev,"relation",metrics),patch.object(ev,"subtype",lambda m,cfg:edge_kind(m,px,frac)):
                res=ev.score(c["saved_boxes"],c["final_boxes"],cfg)
        totals=res["area_only"]; chapters[path]=totals
        sums.update({k:totals[k] for k in ("missed","wrong","split","merge","near_but_wrong","fix_cost")})
        sums.update(totals["near_subtypes"])
    out[name]={"totals":sums,"chapters":chapters}
atomic(run/"diagnosis_rescore.json",json.dumps(dict(guard=guard,scores=out)))
print(guard,[(k,v["totals"]) for k,v in out.items()])
