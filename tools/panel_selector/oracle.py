import json
from pathlib import Path
from unittest.mock import patch
from tools.panel_selector.rescore import metrics,edge_kind
from tools.panel_selector import evaluator as ev
from tools.panel_selector.replay import atomic
r=Path('data/experiments/panel_selector/shadow-01')
d=json.loads((r/'validation_pool.json').read_text())
cfg=ev.load_config(); output={}
for name in ('strict','relaxed'):
    chapters={}
    for chapter,c in d['chapters'].items():
        out=r/'chapters'/Path(chapter).relative_to('data/downloads')
        pool=set(map(tuple,c['final_boxes']))
        for e in map(json.loads,(out/'candidates.jsonl').read_text().splitlines()):
            if e['reason'] in ('yolo_received','yolo_lowconf'):pool.add(tuple(e['box']))
        pool.update(tuple(e['box']) for e in json.loads((out/'deterministic.json').read_text())['candidates'])
        chosen=[]
        for s in c['saved_boxes']:
            hits=[]
            for p in pool:
                if min(s[2],p[2])<=max(s[0],p[0]) or min(s[3],p[3])<=max(s[1],p[1]):continue
                m=metrics(s,p)
                bad=ev.subtype(m,cfg) if name=='strict' else edge_kind(m,12,.03)
                if m['iou']>=.5 and bad is None:hits.append((m['iou'],p))
            if hits:chosen.append(max(hits)[1])
        if name=='strict': res=ev.score(c['saved_boxes'],chosen,cfg)
        else:
            with patch.object(ev,'relation',metrics),patch.object(ev,'subtype',lambda m,cfg:edge_kind(m,12,.03)):
                res=ev.score(c['saved_boxes'],chosen,cfg)
        chapters[chapter]=res['area_only']
    output[name]=chapters
atomic(r/'diagnosis_oracle.json',json.dumps(output))
print([(k,sum(x['fix_cost'] for x in v.values())/len(v)) for k,v in output.items()])
