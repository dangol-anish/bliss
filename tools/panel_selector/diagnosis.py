import json
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np
from tools.panel_selector.evaluator import relation
from tools.panel_selector.replay import atomic

run = Path("data/experiments/panel_selector/shadow-01")
report = json.loads((run/"validation_pool.json").read_text())
rows = []
counts = np.zeros((3,4), int)
for chapter,data in report["chapters"].items():
    folder = run/"chapters"/Path(chapter).relative_to("data/downloads")
    events = list(map(json.loads,(folder/"candidates.jsonl").read_text().splitlines()))
    seams = [e[k] for e in events if e["reason"]=="SEAM" for k in ("upper_end","lower_start")]
    pool = [(p,0) for p in data["final_boxes"]]
    pool += [(e["box"],t) for t,key in enumerate(["yolo_received","yolo_lowconf"],1) for e in events if e["reason"]==key]
    pool += [(e["box"],3) for e in json.loads((folder/"deterministic.json").read_text())["candidates"]]
    for index,s in enumerate(data["saved_boxes"]):
        hits=np.zeros((3,4),bool)
        best=(0,None,None)
        raw=False
        for p,t in pool:
            if min(p[2],s[2])<=max(p[0],s[0]) or min(p[3],s[3])<=max(p[1],s[1]):continue
            m=relation(s,p)
            if m["iou"]>best[0]:best=(m["iou"],p,m["offsets"])
            if t in (1,2) and .3<=m["iou"]<.5:raw=True
            if m["iou"]<.5:continue
            tests=[m["cov"]>=.97 and m["pur"]>=.95]
            for px,frac in [(12,.03),(25,.06)]:
                tests.append(all(abs(delta)<=max(px,frac*(s[(i%2)+2]-s[i%2])) for i,delta in enumerate(m["offsets"])))
            for k,ok in enumerate(tests):
                if ok:hits[k,t:]=True
        counts+=hits
        if not hits[0,3]:
            rows.append(dict(chapter=chapter,index=index,saved=s,best=best,group="B" if best[0]>=.5 else "A",raw=raw,seam=any(s[1]<=v<=s[3] for v in seams)))
a=[r for r in rows if r["group"]=="A"]
b=np.array([r["best"][2] for r in rows if r["group"]=="B"])
summary=dict(recall_counts=counts.tolist(),A=len(a),B=len(b),median=np.median(b,axis=0).tolist(),within={k:int((abs(b).max(axis=1)<=k).sum()) for k in (5,10,15,25)},raw=sum(r["raw"] for r in a),seam=sum(r["seam"] for r in a),series=Counter(Path(r["chapter"]).parent.name for r in a),height=Counter(int(np.searchsorted([400,800,1501],r["saved"][3]-r["saved"][1],side="right")) for r in []))
summary["height"]=dict(Counter(["<400","400-799","800-1500",">1500"][int(np.searchsorted([400,800,1501],r["saved"][3]-r["saved"][1],side="right"))] for r in a))
atomic(run/"diagnosis_geometry.json",json.dumps(dict(summary=summary,rows=rows)))
print(summary)
