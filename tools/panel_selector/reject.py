"""Leave-one-series-out keep/reject analysis on final validation boxes."""
import json, math, random
from collections import Counter,defaultdict
from pathlib import Path
import numpy as np
from PIL import Image
from panel_review import open_strip,latest_strip,read_review,strip_source
from tools.panel_selector.content import RUN,OLD,components
from tools.panel_selector.evaluator import area,intersection,relation
from tools.panel_selector.replay import atomic,file_hash,digest
from tools.panel_selector.content import TRAIN,manifest

VAL=list(OLD)
def features_for(path,final,pool,features,objects,conf,seams,strip):
    rows=[]
    for box in final:
        x1,y1,x2,y2=box; w=x2-x1;h=y2-y1
        with strip.image(y1,y2,x1,x2) as im:
            a=np.asarray(im); mn=a.min(2); mx=a.max(2)
            white=float((mn>=238).mean()); black=float((mx<=32).mean())
            gray=np.asarray(im.convert("L")); mean=float(gray.mean());std=float(gray.std())
        overlaps=[p for p in pool if p!=tuple(box) and relation(box,p)["iou"]>=.3]
        inside=[p for p in pool if p!=tuple(box) and p[0]<=x1 and p[1]<=y1 and p[2]>=x2 and p[3]>=y2]
        contained=[p for p in pool if p!=tuple(box) and x1<=p[0] and y1<=p[1] and x2>=p[2] and y2>=p[3]]
        near=min((abs(y-s) for s in seams for y in (y1,y2)),default=0)
        c=conf.get(tuple(box),[0,0])
        lines=[o for o in objects.get("OCR_LINE",[]) if intersection(box,o)[0]<intersection(box,o)[2] and intersection(box,o)[1]<intersection(box,o)[3]]
        faces=[o for o in objects.get("FACE",[]) if o[0]>=x1 and o[2]<=x2 and o[1]>=y1 and o[3]<=y2]
        fr=sum(tag=="frame" and intersection(box,b)[0]<intersection(box,b)[2] for b,tag in features)
        trace=0
        vals=[*c,w/720,h,w/max(h,1),x1/720,(720-x2)/720,white,black,mean,std,
              len(overlaps),len(inside),len(contained),near,len(lines),len(faces),fr]
        rows.append(vals)
    return np.asarray(rows,float)

def fit_stumps(x,y,z):
    base=np.clip(y.mean(),.01,.99); pred=np.full(len(z),base); fitted=np.full(len(y),base)
    for _ in range(40):
        residual=y-1/(1+np.exp(-np.clip(fitted,-20,20)))
        best=None
        for j in range(x.shape[1]):
            for t in np.unique(np.quantile(x[:,j],np.linspace(.05,.95,19))):
                mask=x[:,j]<=t
                if mask.sum()<20 or (~mask).sum()<20:continue
                a=residual[mask].mean();b=residual[~mask].mean()
                gain=mask.sum()*a*a+(~mask).sum()*b*b
                if best is None or gain>best[0]:best=gain,j,t,a,b,mask
        if not best:break
        _,j,t,a,b,m=best
        fitted+=.15*np.where(m,a,b);pred+=.15*np.where(z[:,j]<=t,a,b)
    return pred

def main():
    data={}; rows=[]; pure={}
    # Derive labels from saved boxes; retain no label-derived value in feature vector.
    for path in VAL:
        final,pool,feats,objects,conf,seams=components(path)
        with open_strip(Path(path),exact=True) as (strip,source):
            saved=read_review(Path(path),source)
            x=features_for(path,final,pool,feats,objects,conf,seams,strip)
        y=[]
        for b in final:
            max_overlap=max((area(intersection(b,s))/area(b) for s in saved),default=0)
            y.append(int(max_overlap<=.10))
        data[path]=(final,x,np.array(y),saved)
    available=[p for p in TRAIN if manifest["chapters"].get(p,{}).get("status")=="complete"]
    train_data={}
    for path in available:
        final,pool,feats,objects,conf,seams=components(path)
        with open_strip(Path(path),exact=True) as (strip,source):
            saved=read_review(Path(path),source);x=features_for(path,final,pool,feats,objects,conf,seams,strip)
        y=[int(max((area(intersection(b,s))/area(b) for s in saved),default=0)<=.10) for b in final]
        train_data[path]=(x,np.array(y))
    outputs={}
    for series in sorted({Path(p).parent.name for p in VAL}):
        test=[p for p in VAL if Path(p).parent.name==series]
        train=[p for p in VAL if Path(p).parent.name!=series]
        xs=[data[p][1] for p in train]+[v[0] for p,v in train_data.items() if Path(p).parent.name!=series]
        ys=[data[p][2] for p in train]+[v[1] for p,v in train_data.items() if Path(p).parent.name!=series]
        x=np.concatenate(xs);y=np.concatenate(ys)
        for p in test:
            final,z,label,saved=data[p];pred=fit_stumps(x,y,z)
            # Feature-threshold baseline selected on other series using CV rows.
            white=x[:,7]
            candidates=np.unique(np.quantile(white,np.linspace(.1,.9,9)))
            options=[(np.mean((white>=t)==y),t,True) for t in candidates]
            options.extend((np.mean((white<=t)==y),t,False) for t in candidates)
            accuracy,t,direction=max(options)
            outputs[p]=dict(labels=label.tolist(), learned=pred.tolist(),white_values=z[:,7].tolist(),
                baseline_threshold=float(t),baseline_direction="high" if direction else "low",
                baseline_score=float(accuracy), training_boxes=len(y))
    atomic(RUN/"content_analysis"/"reject_cv.json",json.dumps({"features":["conf_mw","conf_mh","width","height","aspect","left_margin","right_margin","white","black","gray_mean","gray_std","overlap_count","contains_count","contained_count","seam_distance","ocr_count","face_count","frame_count"],"available_training_chapters":available,"results":outputs}))
if __name__=="__main__":main()
