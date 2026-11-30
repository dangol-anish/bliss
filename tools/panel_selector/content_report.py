from tools.panel_selector.content import *
from tools.panel_selector.validation import FIXTURES

def main():
    results=json.loads((OUT/"results.json").read_text())["data"]
    offsets=json.loads((OUT/"offsets.json").read_text())["data"]
    guards={}
    for id_ in ("09","10","11","12"):
        n,s=FIXTURES[id_]; path=f"data/downloads/Absolute Regression/Episode {n}"
        final,_,_,objects,_,_=components(path)
        with open_strip(Path(path),exact=True) as (strip,source):
            saved=read_review(Path(path),source)
            p=max(final,key=lambda b:relation(s,b)["iou"])
            sides=inspect(strip,s,p,objects,saved)
            guards[id_]=sides
            assert any(side["reasons"] for side in sides),id_
    dump("fixture_guards.json",guards)
    def summary(group,k):
        rows=[results[p][k] for p in group]
        return (sum(x["fixes"] for x in rows)/len(rows),sum(x["fixes"]==0 for x in rows),
                sum(x["harmless"] for x in rows)/max(1,sum(x["matched"] for x in rows)))
    methods=["current","constant","snap","learned","oracle"]
    totals={k:summary(results,k) for k in methods}
    report=["# Content-aware validation", "", "| Series | Current | Constant | Snap | Learned | Oracle |",
            "|---|---:|---:|---:|---:|---:|",""]
    report.pop()
    for g in ["All",*sorted({Path(p).parent.name for p in results})]:
        paths=[p for p in results if g=="All" or Path(p).parent.name==g]
        report.append("| "+g+" | "+" | ".join(f"{v[0]:.2f} / {v[2]:.1%}" for v in (summary(paths,k) for k in methods))+" |")
    report+=["","Each cell gives fixes per chapter / share of assigned pairs with no harmful side. Training excludes the scored series, including all its training-split chapters. The learned model uses squared-error gradient boosting with regression stumps. Each fold includes available training chapters and other validation series. Feature snapping uses the closest eligible feature within 64 px. Constant offsets are coordinate-wise training medians.","","## Meaningful fixes",""]
    for k in ["current","oracle"]:
        counts=Counter(); kinds=Counter(); reasons=Counter()
        for sys in results.values():
            row=sys[k];counts.update(row["counts"])
            for pair in row["pairs"]:
                sides=[s for s in pair["sides"] if s["reasons"]]
                if sides:
                    kinds["+".join(sorted({s["kind"] for s in sides}))]+=1
                    reasons.update({reason for side in sides for reason in side["reasons"]})
        report.append(f"- {k}: {dict(counts)}, harmful resize {dict(kinds)}, reason counts {dict(reasons)}. A resize counts as one action even when multiple sides fail.")
    report+=["","## Offset structure","", "Values are pixel offsets in left, top, right, bottom order. Each entry gives the median and middle 50% interval, followed by the most frequent exact value and its share.",""]
    for field in ["series","frame","height","path"]:
        for key in sorted({row[field] for row in offsets}):
            values=np.array([r["offsets"] for r in offsets if r[field]==key])
            stats=[]
            for col in values.T:
                mode,num=Counter(col).most_common(1)[0]
                q=np.percentile(col,[25,50,75])
                stats.append(f"{q[1]:g} [{q[0]:g},{q[2]:g}], mode {mode} ({num/len(col):.0%})")
            report.append(f"- {key} ({len(values)} matches): "+" | ".join(stats))
    exact=[p for p,c in OLD.items() if c["final_boxes"]==c["saved_boxes"]]
    constant=[p for p in results if len({tuple(r["offsets"]) for r in offsets if r["path"]==p})==1]
    report+=["",f"Exact whole chapters: {exact}. Chapters with one identical offset vector across matches: {constant}.",
             "The detector rounds and clips the bottom to its inference window (panel_detection.py:291). Window overlap is defined at line 219. The head adjustment changes only the top (line 96); line 100 appends the existing bottom. No fixed final-bottom padding appears in this path.",
             "", "## Distances to dumped features", ""]
    measurements={}
    for tag in ["frame","gutter","text cluster"]:
        groups=defaultdict(list)
        for path,c in OLD.items():
            _,_,features,_,_,_=components(path)
            subset=[x for x in features if x[1]==tag]
            if tag=="text cluster":
                clusters=[]
                for line in sorted((b for b,t in features if t=="text line"),key=lambda b:(b[1],b[0])):
                    related=[b for b in clusters if line[1] <= b[3]+12 and line[3]>=b[1]
                             and min(line[2],b[2])>max(line[0],b[0])]
                    for b in related:clusters.remove(b)
                    boxes=[line,*related]
                    clusters.append([min(b[0] for b in boxes),min(b[1] for b in boxes),
                                     max(b[2] for b in boxes),max(b[3] for b in boxes)])
                subset=[(b,tag) for b in clusters]
            for label,boxes in [("saved",c["saved_boxes"]),("candidate",c["final_boxes"])]:
                values=[[nearest(box,subset,i)[0] for i in range(4)] for box in boxes]
                measurements.setdefault(path,{}).setdefault(tag,{})[label]=values
                groups[label].extend(v for row in values for v in row)
        shares={k:sum(v is not None and abs(v)<=CFG["feature_alignment"] for v in a)/len(a) for k,a in groups.items()}
        report.append(f"- {tag}: saved {shares['saved']:.2%}, current {shares['candidate']:.2%} within 5 px. Difference {100*(shares['saved']-shares['candidate']):+.2f} percentage points.")
    dump("all_edge_distances.json",measurements)
    report+=["","Frame/gutter extents and OCR lines are proxies from existing dumps. Absent detections count as outside 5 px. Gutter side edges are inferred artwork margins. Text clusters join overlapping horizontal spans with vertical gap at most 12 px; the production OCR covers selected patches.","",
             "## Content thresholds","",json.dumps(CFG,sort_keys=True),"",
             "Background uses near-white or near-black RGB thresholds and local luminance range. A line-like contrast response is a frame proxy. Neighboring saved boxes identify excess that overlaps another panel for scoring only. Cut or included OCR/face geometry is measured by positive overlap with the side strip. Image content and bubbles without annotations are identified by foreground fraction. The fixture guards passed at the original thresholds."]
    report+=["","## Validation chapters","",
             "| Chapter | Strict current | Relaxed current | Content current | Content oracle | Harmful matches |",
             "|---|---:|---:|---:|---:|---:|"]
    relaxed=json.loads((RUN/"diagnosis_rescore.json").read_text())["scores"]["relaxed"]["chapters"]
    for path,sys in results.items():
        report.append(f"| {path.removeprefix('data/downloads/')} | {OLD[path]['area_only']['fix_cost']} | {relaxed[path]['fix_cost']} | {sys['current']['fixes']} | {sys['oracle']['fixes']} | {sys['current']['harmful']} |")
    report+=["","## Reproduction","",
             "Per-pair side offsets, foreground fractions and reasons are stored in content_analysis/results.json. "
             "content_analysis/pool_pairs.json lists all IoU-eligible candidates in descending IoU order for each saved crop. "
             "The first entry is the best-IoU candidate. The oracle chooses the highest-IoU candidate with all sides harmless. "
             "Training-split chapters included at startup are recorded in content_analysis/training_snapshot.json. "
             "A missing deterministic-feature dump yields no frame or gutter landmarks for that chapter."]
    atomic(RUN/"report_content_validation.md","\n".join(report))
    candidates=["constant","snap","learned"]
    best=min(candidates,key=lambda k:totals[k][0]); current=totals["current"][0]
    improvement=1-totals[best][0]/current
    wins=totals["learned"][0]<min(totals["constant"][0],totals["snap"][0])
    if current<10:recommend=f"The workload was overstated. The content-aware baseline requires {current:.2f} fixes per chapter."
    elif wins and improvement>=.30:recommend="Recommend the held-out test and shadow mode."
    else:recommend="Stop the model approach and keep only the UI work."
    verdict=["# Content-aware verdict","",f"**{recommend}**","",
             "| Validation method | Fixes per chapter | Zero-fix chapters |","|---|---:|---:|"]
    for k in methods:verdict.append(f"| {k} | {totals[k][0]:.2f} | {totals[k][1]}/20 |")
    verdict+=["",f"The best refinement was {best}, a {improvement:.1%} reduction in fixes. The learned method {'beat' if wins else 'did not beat'} both rules on average.",
              "",f"Earlier strict / relaxed scoring gave 29.10 / 29.20 current fixes per chapter and 15.85 / 15.95 oracle fixes. The content-aware rule flags all four resize fixtures.",
              "","**Three risks**","",
              "1. Sparse OCR and face detection can miss a cut through important content.",
              "2. Thresholds for dark or light background, frame lines and neighboring artwork approximate a reviewer’s judgment.",
              "3. The ten validation series provide limited evidence about new styles, and saved crops have no edit history.",
              "","[Full analysis](report_content_validation.md) · [Native-resolution examples](content-contact-sheet.jpg)"]
    atomic(RUN/"VERDICT2.md","\n".join(verdict))
    canvas=Image.new("RGB",(1040,840),"white"); draw=ImageDraw.Draw(canvas)
    for group,harm in enumerate([False,True]):
        cases=[(p,r) for p,sys in results.items() for r in sys["current"]["pairs"] if r["sides"] and r["harmful"]==harm]
        draw.text((2,group*420),f"{'Harmful' if harm else 'Harmless'} offsets: current (red), saved (yellow)",fill="black")
        for i,(path,r) in enumerate(rng.sample(cases,min(6,len(cases)))):
            s,p=r["saved"],r["candidate"]
            side=max([a for a in r["sides"] if bool(a["reasons"])==harm],key=lambda a:abs(a["offset"]))["side"]
            cx=(s[0]+s[2])//2 if side%2 else (s[side]+p[side])//2
            cy=(s[1]+s[3])//2 if not side%2 else (s[side]+p[side])//2
            with open_strip(Path(path),exact=True) as (strip,_):
                left=int(np.clip(cx-85,0,550));top=int(np.clip(cy-85,0,strip.height-170))
                with strip.image(top,top+170,left,left+170) as image:
                    for j,(b,color) in enumerate(((p,"red"),(s,"yellow"))):
                        tile=image.copy();ImageDraw.Draw(tile).rectangle((b[0]-left,b[1]-top,b[2]-left,b[3]-top),outline=color,width=2)
                        canvas.paste(tile,((i%3)*345+j*171,group*420+24+(i//3)*190))
    canvas.save(RUN/"content-contact-sheet.jpg",quality=88)
    print(totals,flush=True)

if __name__=="__main__":main()
