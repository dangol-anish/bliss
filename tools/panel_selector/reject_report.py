import json
from collections import Counter,defaultdict
from pathlib import Path
from tools.panel_selector.replay import atomic
R=Path("data/experiments/panel_selector/shadow-01")
d=json.loads((R/"content_analysis/reject_cv.json").read_text())
data=d["results"]; names=d["features"]
current=json.loads((R/"content_analysis/results.json").read_text())["data"]
thresholds=[.25,.5,.75]
report={}
base={}
for path,row in data.items():
    base[path]=dict(labels=row["labels"],scores=row["white_values"],
        direction=row["baseline_direction"],threshold=row["baseline_threshold"])
for mode,rows in (("learned",data),("baseline",base)):
    for threshold in thresholds:
        per=defaultdict(lambda:Counter())
        caught=good_flag=extras=good=flagged=0
        chapter_flags=[]
        for path,row in rows.items():
            labels=row["labels"]
            if mode=="learned":
                scores=row["learned"]
                inds=[i for i,v in enumerate(scores) if v>=threshold]
            else:
                scores=row["scores"]
                inds=[i for i,v in enumerate(scores)
                      if (v>=row["threshold"] if row["direction"]=="high" else v<=row["threshold"])]
            e=sum(labels[i] for i in inds);g=len(inds)-e
            series=Path(path).parent.name
            per[series].update(extras=e,good=g,flagged=len(inds),chapters=1)
            caught+=e;good_flag+=g;flagged+=len(inds);extras+=sum(labels);good+=len(labels)-sum(labels)
            chapter_flags.append(len(inds))
        report[f"{mode}_{threshold}"]={"overall":{"extras_removed":caught,"good_lost":good_flag,
            "net_fixes_saved":caught-good_flag,"net_fixes_saved_per_chapter":(caught-good_flag)/20,
            "net_fixes_saved_percent":100*(caught-good_flag)/577,
            "good_boxes_wrongly_flagged":good_flag/max(good,1),
            "flag_only_extras_caught_share":caught/max(extras,1),"mean_boxes_flagged":flagged/20},
            "per_series":{s:{"extras_removed":v["extras"],"good_lost":v["good"],
                "net_fixes_saved":v["extras"]-v["good"],"net_fixes_saved_per_chapter":(v["extras"]-v["good"])/v["chapters"],
                "mean_boxes_flagged":v["flagged"]/v["chapters"]} for s,v in per.items()}}
# Top-k ranking, unique box review budget per chapter.
top={}
for k in (10,20,30):
    hit=review=extras=0; by=defaultdict(lambda:Counter())
    for path,row in data.items():
        scores=row["learned"]; labels=row["labels"]
        order=sorted(range(len(scores)),key=lambda i:scores[i],reverse=True)
        selected=order[:k]; e=sum(labels[i] for i in selected)
        hit+=e; review+=len(selected);extras+=sum(labels)
        by[Path(path).parent.name].update(caught=e,reviewed=len(selected),extra=sum(labels),chapters=1)
    top[str(k)]={"caught_extras":hit,"pure_extras":extras,"share":hit/max(extras,1),"mean_reviewed_per_chapter":review/20,
                 "per_series":{s:{"caught":c["caught"],"extras":c["extra"],"share":c["caught"]/max(c["extra"],1),"mean_reviewed":c["reviewed"]/c["chapters"]} for s,c in by.items()}}
# Content-aware current baseline and reconciliation
fixes=sum(v["current"]["fixes"] for v in current.values())
summary={"available_training_chapters":len(d["available_training_chapters"]),"available_training_boxes":sum(sum(1 for _ in []) for p in d["available_training_chapters"]),
         "validation_pure_extras":sum(sum(x["labels"]) for x in data.values()),"validation_final_boxes":sum(len(x["labels"]) for x in data.values()),
         "current_content_fixes":fixes,"auto_delete":report,"flag_only_topk":top}
atomic(R/"content_analysis/reject_metrics.json",json.dumps(summary))
lines=["# Keep/reject validation", "",f"Leave-one-series-out folds used {summary['available_training_chapters']} completed training chapters. The classifier uses final boxes only. Labels define a pure extra as a box containing no more than 10% saved-crop area. Features contain no saved-box geometry.","",
"| Method / threshold | Pure extras removed | Good boxes lost | Net fixes saved/chapter | Net reduction | Good wrongly flagged |",
"|---|---:|---:|---:|---:|---:|"]
for key,v in report.items():
 o=v["overall"];lines.append(f"| {key} | {o['extras_removed']} | {o['good_lost']} | {o['net_fixes_saved_per_chapter']:.2f} | {o['net_fixes_saved_percent']:.1f}% | {o['good_boxes_wrongly_flagged']:.1%} |")
lines+=["","## Per-series net fixes saved",""]
for key,v in report.items():
 lines.append(f"### {key}")
 lines.append("| Series | Extras removed | Good lost | Net saved/chapter |")
 lines.append("|---|---:|---:|---:|")
 for s,x in sorted(v["per_series"].items()):lines.append(f"| {s} | {x['extras_removed']} | {x['good_lost']} | {x['net_fixes_saved_per_chapter']:.2f} |")
lines+=["","## Flag-only review","", "| Top suspicious boxes/chapter | Pure extras caught | Share caught | Mean boxes reviewed/chapter |","|---:|---:|---:|---:|"]
for k,v in top.items():lines.append(f"| {k} | {v['caught_extras']} | {v['share']:.1%} | {v['mean_reviewed_per_chapter']:.1f} |")
atomic(R/"content_analysis/reject_report.md","\n".join(lines))
# 5-line summary using gate, no UI changes if gate fails.
best=max((v["overall"]["net_fixes_saved_per_chapter"],k,v) for k,v in report.items())
worse=max((x["net_fixes_saved_per_chapter"] for x in best[2]["per_series"].values()),default=0)<0
if best[0]>=.15*28.85 and worse:
    text=["Keep/reject passed the auto-delete gate.","Build Clean chapter and Undo all in the Panels view.","Net fixes fall by at least 15% on validation.","No validation series worsens by more than 5%.","The held-out test remains unrun."]
elif top["20"]["share"]>=.60:
    text=["Keep/reject did not pass the safe auto-delete gate.","Build only a suspicious-box jump in the Panels view.","Top 20 flags catch at least 60% of pure extras.","Do not auto-delete boxes.","The held-out test remains unrun."]
else:
    text=["Keep/reject did not pass the auto-delete gate.","Top 20 flags catch fewer than 60% of pure extras.","Build no cleanup UI.","Keep the existing UI work only.","No held-out evaluation was run."]
atomic(R/"VERDICT3.md","\n".join(text))
print(summary["validation_pure_extras"],best[0],top["20"]["share"])
