"""Content-aware validation only; run with nice -n 15 and single-threaded BLAS."""
import json, random
from collections import Counter, defaultdict
from pathlib import Path
from functools import lru_cache
import numpy as np
from scipy.ndimage import maximum_filter, minimum_filter
from PIL import Image,ImageDraw
from panel_review import open_strip,read_review
from tools.panel_selector.evaluator import area,intersection,relation,score,load_config
from tools.panel_selector.replay import atomic,digest,file_hash

RUN=Path("data/experiments/panel_selector/shadow-01")
CFG=json.loads(Path(__file__).with_name("content_config.json").read_text())
HASH=digest([CFG,file_hash(Path(__file__))])
OUT=RUN/"content_analysis"
OUT.mkdir(exist_ok=True)
OLD=json.loads((RUN/"validation_pool.json").read_text())["chapters"]
manifest=json.loads((RUN/"manifest.json").read_text())
training=json.loads((RUN/"training_selection_manifest.json").read_text())["training_selection"]
TRAIN=[r["chapter"] for r in training if manifest["chapters"].get(r["chapter"],{}).get("status")=="complete"]
rng=random.Random(CFG["seed"])


def dump(name,data):
    atomic(OUT/name,json.dumps({"config_hash":HASH,"data":data},ensure_ascii=False))


def overlap(a,b):
    return area(intersection(a,b))>0


def nearest(box,features,i):
    # Require overlap on the perpendicular axis. Compare only like-oriented edges.
    axis=i%2
    matches=[(int(b[j])-box[i],tag) for b,tag in features
             if min(b[3-axis],box[3-axis])>max(b[1-axis],box[1-axis])
             for j in (axis,axis+2)]
    return min(matches,key=lambda x:abs(x[0]),default=(None,None))


def vector(box,features,conf,seams):
    near=[nearest(box,features,i) for i in range(4)]
    return [box[0],box[2],box[2]-box[0],box[3]-box[1],*conf.get(tuple(box),[0,0]),
            min((abs(box[1]-s) for s in seams),default=0),
            *[np.clip(x,-200,200) if x is not None else 201 for x,_ in near]]


def components(path):
    folder=RUN/"chapters"/Path(path).relative_to("data/downloads")
    events=list(map(json.loads,(folder/"candidates.jsonl").read_text().splitlines()))
    pool=set(); conf=defaultdict(lambda:[0,0]); features=[]; objects=defaultdict(list); seams=[]
    for e in events:
        tag=e["reason"]
        if tag in ("yolo_received","yolo_lowconf"):
            box=tuple(e["box"])
            if area(box):
                pool.add(box)
                conf[box][e["style"]]=max(conf[box][e["style"]],e["confidence"])
        if tag in ("OCR_LINE","FACE"):
            objects[tag].append(e["box"])
            if tag=="OCR_LINE":features.append((e["box"],"text line"))
        if tag=="SEAM":seams.extend((e["upper_end"],e["lower_start"]))
        if tag=="FINAL":final=e["boxes"]
    det=folder/"deterministic.json"
    if det.exists():
        for e in json.loads(det.read_text())["candidates"]:
            pool.add(tuple(e["box"]))
            features.extend((e["box"],tag) for tag in e["sources"] if tag in ("frame","gutter"))
    pool.update(map(tuple,final))
    return final,sorted(pool),features,objects,conf,seams


def side_rect(s,p,i):
    axis=i%2
    excess=(p[i]-s[i])*(1 if i>=2 else -1)>0
    box=list(p if excess else s)
    box[axis],box[axis+2]=sorted((s[i],p[i]))
    return box,excess


def inspect(strip,s,p,objects,others):
    sides=[]
    for i in range(4):
        offset=p[i]-s[i]
        if abs(offset)<=max(CFG["edge_px"],CFG["edge_fraction"]*(s[i%2+2]-s[i%2])):continue
        rect,excess=side_rect(s,p,i)
        reasons=set(); bg=0; total=0
        for t in range(rect[1],rect[3],512):
            b=min(t+512,rect[3])
            with strip.image(t,b,rect[0],rect[2]) as image:
                pix=np.asarray(image); gray=np.asarray(image.convert("L"))
                flat=maximum_filter(gray,CFG["kernel"])-minimum_filter(gray,CFG["kernel"])<=CFG["local_range"]
                plain=((pix.min(2)>=CFG["white"])|(pix.max(2)<=CFG["black"])) & flat
                bg+=int(plain.sum());total+=plain.size
                if excess:
                    for g in (gray,gray.T):
                        if g.shape[0]<3 or g.shape[1]<CFG["frame_min"]:continue
                        mid=g[1:-1].astype(int)
                        strokes=(mid<=CFG["frame_dark"]) & ((np.maximum(g[:-2],g[2:]).astype(int)-mid)>=CFG["frame_contrast"])
                        if (strokes.sum(1)>=max(CFG["frame_min"],g.shape[1]*CFG["frame_fraction"])).any():
                            reasons.add("frame-like line")
        for tag,boxes in objects.items():
            if any(overlap(rect,o) for o in boxes):reasons.add(tag)
        if excess and any(overlap(rect,o) for o in others if o!=s):reasons.add("neighboring saved artwork")
        fraction=1-bg/max(total,1)
        if (excess and bg/max(total,1)<CFG["excess_background"]) or (not excess and fraction>CFG["shortfall_foreground"]):
            reasons.add("non-background artwork or bubble")
        sides.append(dict(side=i,offset=offset,kind="too_big" if excess else "too_small",
                          foreground=round(fraction,5),reasons=sorted(reasons)))
    return sides


def matches(saved,pred):
    result=score(saved,pred,load_config())
    return result,[e for e in result["events"] if e["category"] in ("correct","near_but_wrong")]


def evaluate(strip,saved,pred,objects):
    result,pairs=matches(saved,pred)
    cost=result["area_only"]["fix_cost"]-result["area_only"]["near_but_wrong"]
    details=[]; harmful=0
    for e in pairs:
        s=saved[e["saved"][0]]; p=pred[e["predicted"][0]]
        sides=inspect(strip,s,p,objects,saved)
        bad=any(x["reasons"] for x in sides)
        harmful+=bad
        details.append(dict(saved=s,candidate=p,sides=sides,harmful=bad))
    return dict(fixes=cost+harmful,matched=len(pairs),harmless=len(pairs)-harmful,
                harmful=harmful,counts={k:result["area_only"][k] for k in ("missed","wrong","split","merge")},pairs=details)


def boost(x,y,z):
    # Squared-error gradient boosting with depth-one regression trees.
    base=np.median(y,axis=0); fit=np.tile(base,(len(x),1)); pred=np.tile(base,(len(z),1))
    for side in range(4):
        masks=[(j,t,x[:,j]<=t) for j in range(x.shape[1]) for t in np.unique(np.quantile(x[:,j],np.linspace(.04,.96,24)))]
        masks=[v for v in masks if min(v[2].sum(),(~v[2]).sum())>=CFG["min_leaf"]]
        for _ in range(CFG["boost_rounds"]):
            residual=y[:,side]-fit[:,side]; best=None
            for j,t,m in masks:
                a=residual[m].mean(); b=residual[~m].mean()
                gain=m.sum()*a*a+(~m).sum()*b*b
                if best is None or gain>best[0]:best=(gain,j,t,m,a,b)
            if best is None:break
            _,j,t,m,a,b=best
            fit[:,side]+=CFG["learning_rate"]*np.where(m,a,b)
            pred[:,side]+=CFG["learning_rate"]*np.where(z[:,j]<=t,a,b)
    return pred


def main():
    training=[]; inputs={}
    for path in [*OLD,*TRAIN]:
        final,pool,features,objs,conf,seams=components(path)
        with open_strip(Path(path),exact=True) as (strip,source):
            saved=read_review(Path(path),source)
            if saved is None:raise ValueError(path)
            _,paired=matches(saved,final)
            for e in paired:
                p=final[e["predicted"][0]];s=saved[e["saved"][0]]
                training.append((Path(path).parent.name,vector(p,features,conf,seams),np.subtract(s,p)))
            if path in OLD:inputs[path]=(saved,final,pool,features,objs,conf,seams)
    results={}; offsets=[]; landmarks=[]; pool_pairs={}
    for path,(saved,final,pool,features,objs,conf,seams) in inputs.items():
        series=Path(path).parent.name
        x=np.array([v for g,v,d in training if g!=series]); y=np.array([d for g,v,d in training if g!=series])
        z=np.array([vector(p,features,conf,seams) for p in final])
        shifts={"constant":np.tile(np.median(y,axis=0),(len(z),1)),
                "snap":np.where(abs(z[:,-4:])<=CFG["snap_limit"],z[:,-4:],0),"learned":boost(x,y,z)}
        with open_strip(Path(path),exact=True) as (strip,_):
            systems={"current":evaluate(strip,saved,final,objs)}
            for name,delta in shifts.items():
                boxes=np.rint(np.array(final)+delta).astype(int)
                boxes[:,::2]=boxes[:,::2].clip(0,720);boxes[:,1::2]=boxes[:,1::2].clip(0,strip.height)
                boxes=[b.tolist() if area(b)>0 else p for b,p in zip(boxes,final)]
                systems[name]=evaluate(strip,saved,boxes,objs)
            chosen=[]; pool_pairs[path]=[]
            for s in saved:
                hits=sorted([(relation(s,p)["iou"],p) for p in pool if overlap(s,p)],reverse=True)
                candidates=[]
                for iou,p in hits:
                    if iou<.5:break
                    sides=inspect(strip,s,p,objs,saved)
                    bad=any(side["reasons"] for side in sides)
                    candidates.append(dict(box=p,iou=iou,sides=sides,harmful=bad))
                pool_pairs[path].append(dict(saved=s,candidates=candidates))
                good=next((v for v in candidates if not v["harmful"]),None)
                if good:chosen.append(good["box"])
            systems["oracle"]=evaluate(strip,saved,list(dict.fromkeys(chosen)),objs)
            results[path]=systems
            for row in systems["current"]["pairs"]:
                s,p=row["saved"],row["candidate"]
                frame=any(tag=="frame" and overlap(b,s) and relation(s,b)["iou"]>=.5 for b,tag in features)
                h=s[3]-s[1]
                offsets.append(dict(path=path,series=series,frame="frame proxy" if frame else "no frame evidence",
                    height="<400" if h<400 else "400-799" if h<800 else "800-1500" if h<=1500 else ">1500",
                    offsets=[a-b for a,b in zip(p,s)]))
                for tag in ("frame","gutter","text line"):
                    subset=[f for f in features if f[1]==tag]
                    landmarks.append(dict(path=path,tag=tag,saved=[nearest(s,subset,i)[0] for i in range(4)],
                                          candidate=[nearest(p,subset,i)[0] for i in range(4)]))
        dump("checkpoint-"+str(len(results))+".json",dict(path=path,systems=systems,pool=pool_pairs[path]))
    dump("results.json",results);dump("pool_pairs.json",pool_pairs);dump("offsets.json",offsets);dump("features.json",landmarks)
    dump("training_snapshot.json",TRAIN)
    return results

if __name__=="__main__":main()
