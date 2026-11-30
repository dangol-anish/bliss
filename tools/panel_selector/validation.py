"""Measure the validation pool and stop before selection when G0 fails."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
import sys

from panel_review import latest_strip, read_review, strip_source
from tools.panel_selector.evaluator import load_config, relation, score, subtype
from tools.panel_selector.replay import ROOT, RUNS, SPLIT, atomic, digest, encode, file_hash

TIERS = ("FINAL", "yolo_received", "yolo_lowconf", "deterministic")
FIXTURES = {
    "01": (5, [69, 6018, 641, 6247]), "02": (5, [75, 20387, 657, 21530]),
    "03": (5, [0, 22840, 422, 23119]), "04": (5, [9, 24524, 714, 25594]),
    "05": (5, [46, 9562, 585, 10089]), "06": (5, [0, 25152, 701, 28320]),
    "07": (5, [153, 44172, 693, 44654]), "08": (5, [11, 60195, 595, 60772]),
    "09": (3, [0, 3527, 720, 5267]), "10": (3, [10, 34496, 720, 34982]),
    "11": (3, [0, 95217, 716, 95644]), "12": (5, [1, 52291, 720, 54030]),
}


def percent(count, total):
    return f"{100*count/total:.2f}%" if total else "—"


def load_chapter(run, chapter, state, cfg):
    out = run / "chapters" / chapter.relative_to("data/downloads")
    replay = out / "candidates.jsonl"
    if file_hash(replay) != state["output_sha256"]:
        raise ValueError(f"Replay digest changed for {chapter}")
    subprocess.run([sys.executable, "-B", "-m", "tools.panel_selector.generators",
                    run.name, str(chapter)], cwd=ROOT, check=True)
    derived = json.loads((out / "deterministic.json").read_text())
    events = list(map(json.loads, replay.read_text().splitlines()))
    folder = ROOT / chapter
    source = strip_source(latest_strip(folder))
    saved = read_review(folder, source)
    if source != state["source"] or saved is None:
        raise ValueError(f"Missing or changed source for {chapter}")
    final = next(e["boxes"] for e in events if e["reason"] == "FINAL")
    faces = [e["box"] for e in events if e["reason"] == "FACE"]
    lines = [e["box"] for e in events if e["reason"] == "OCR_LINE"]
    seams = {e[key] for e in events if e["reason"] == "SEAM" for key in ("upper_end", "lower_start")}
    candidates = {tier: defaultdict(set) for tier in TIERS}
    for box in final:
        candidates["FINAL"][tuple(box)].add("FINAL")
    for e in events:
        if e["reason"] in TIERS[1:3]:
            box = tuple(e["box"])
            if box[0] < box[2] and box[1] < box[3]:
                candidates[e["reason"]][box].add(e["reason"] + (":manhwa" if e["style"] == 0 else ":manhua"))
    for e in derived["candidates"]:
        candidates["deterministic"][tuple(e["box"])].update(e["sources"])
    reachable = []
    for s in saved:
        by_tier = {}
        for tier, boxes in candidates.items():
            hits = {}
            for p, tags in boxes.items():
                if p[1] >= s[3] or p[3] <= s[1]:
                    continue
                r = relation(s, p)
                if r["iou"] >= cfg.match_iou and subtype(r, cfg) is None:
                    hits[p] = sorted(tags)
            by_tier[tier] = hits
        reachable.append(by_tier)
    return {"saved": saved, "seams": seams, "reachable": reachable, "final": final,
            "current": score(saved, final, cfg, faces=faces, text_lines=lines),
            "generator_hash": derived["config_hash"]}


def summaries(chapters):
    strata = defaultdict(Counter)
    for chapter, data in chapters.items():
        for saved, hits in zip(data["saved"], data["reachable"]):
            height = saved[3]-saved[1]
            bucket = "<400" if height < 400 else "400–799" if height < 800 else "800–1500" if height <= 1500 else ">1500"
            seam = any(saved[1] <= y <= saved[3] for y in data["seams"])
            tiers = [tier for tier in TIERS if hits[tier]]
            for key in ("All", f"Series / {chapter.parent.name}", f"Height / {bucket}",
                        f"Seam / {'touches' if seam else 'clear'}"):
                counts = strata[key]
                counts["total"] += 1
                if len(tiers) == 1:
                    counts[f"only_{tiers[0]}"] += 1
                if tiers:
                    counts[f"first_{tiers[0]}"] += 1
                    for tier in TIERS[TIERS.index(tiers[0]):]:
                        counts[tier] += 1
    return strata


def fixture_rows(fixtures, cfg):
    rows = []
    for id_, (episode, focus) in FIXTURES.items():
        data = fixtures[episode]
        observed = [(i, relation(s, focus)["iou"]) for i, s in enumerate(data["saved"])]
        current = max((relation(focus, p)["iou"] for p in data["final"]), default=0)
        anchors = [i for i, iou in observed if iou >= cfg.match_iou]
        if id_ in {"06", "08"}:
            anchors = []
            for i, saved in enumerate(data["saved"]):
                pair = relation(saved, focus)
                if (pair["iou"] >= cfg.pair_iou or pair["cov"] >= cfg.pair_coverage
                        or pair["pur"] >= cfg.pair_purity):
                    anchors.append(i)
        tags = {tag for i in anchors for hits in data["reachable"][i].values() for values in hits.values() for tag in values}
        unreachable = bool(anchors) and any(not any(data["reachable"][i].values()) for i in anchors)
        rows.append({"id": id_, "outcome": "not reachable" if unreachable else "not fixed",
                     "sources": sorted(tags), "current_focus_iou": round(current, 3),
                     "saved_anchors": len(anchors)})
    return rows


def write_report(run, chapters, fixtures, cfg, manifest):
    strata = summaries(chapters)
    all_ = strata["All"]
    passed = all_["deterministic"] / all_["total"] >= .98
    replay_identity = {"replay": manifest["config_hash"], "evaluator": cfg.__dict__,
                       "evaluator_code": file_hash(Path(__file__).with_name("evaluator.py")),
                       "report_code": file_hash(Path(__file__)),
                       "generator": {str(p): d["generator_hash"] for p, d in chapters.items()}}
    hash_ = digest(replay_identity)
    gain = 100*(all_["yolo_received"]-all_["FINAL"])/all_["total"]
    total_cost = sum(d["current"]["area_only"]["fix_cost"] for d in chapters.values())
    strict_cost = sum(d["current"]["strict"]["fix_cost"] for d in chapters.values())
    fixture = fixture_rows(fixtures, cfg)
    header = (f"G0 {'PASS' if passed else 'FAIL'} at {all_['deterministic']:,}/{all_['total']:,} "
              f"({percent(all_['deterministic'], all_['total'])}), with a 98% minimum.")
    report = ["# Validation report", "", header, "",
              f"Received proposals add {gain:.2f} percentage points over final boxes."
              + (" That is below one point, so the selector-first case is weak." if gain < 1 else ""),
              "", "The tiers first supply " + " / ".join(str(all_[f"first_{tier}"]) for tier in TIERS)
              + " saved crops in order.", "", "## Cumulative pool recall", "",
              "| Group | Saved | Final | + received | + low confidence | + deterministic | Exclusive final / received / low / deterministic |",
              "|---|---:|---:|---:|---:|---:|---|"]
    for name, c in sorted(strata.items()):
        recall = " | ".join(percent(c[tier], c["total"]) for tier in TIERS)
        exclusive = " / ".join(str(c[f"only_{tier}"]) for tier in TIERS)
        report.append(f"| {name} | {c['total']} | {recall} | {exclusive} |")
    report += ["", "## Current pipeline", "",
               "| Chapter | Saved | Correct | Near | Split | Missed | Merge | Wrong | Fixes | Strict fixes | Zero fix |",
               "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for p, d in chapters.items():
        c = d["current"]["area_only"]
        values = " | ".join(str(c[k]) for k in ("correct", "near_but_wrong", "split", "missed", "merge", "wrong", "fix_cost"))
        report.append(f"| {p.parent.name} / {p.name} | {len(d['saved'])} | {values} | {d['current']['strict']['fix_cost']} | {c['zero_fix']} |")
    report += ["", f"Current total fixes are {total_cost} area-only and {strict_cost} strict.",
               "", "## Fixture diagnosis", "",
               "| ID | Outcome | Correct candidate source | Current closest box IoU | Saved anchors |",
               "|---|---|---|---:|---:|"]
    for row in fixture:
        report.append(f"| {row['id']} | {row['outcome']} | {', '.join(row['sources']) or '—'} | {row['current_focus_iou']} | {row['saved_anchors']} |")
    report += ["", "The fixture focus may describe a current extra or fragment. Saved anchors are inferred from overlap. "
               "A zero-anchor result cannot establish candidate reachability for the associated artwork.",
               "", "## Limits", "",
               "Saved geometry does not establish review provenance, and the production OCR calls cover selected patches. "
               "To diagnose the remaining errors, retain the initial proposal beside the saved review and capture "
               "bounded full-strip OCR geometry and confidence in shadow mode.",
               "", f"Config hash `{hash_}`.", ""]
    atomic(run / "validation_pool.json", encode({"config_hash": hash_, "identity": replay_identity,
          "strata": strata, "gate_g0": passed, "fixtures": fixture,
          "chapters": {str(p): {**d["current"], "saved_boxes": d["saved"], "final_boxes": d["final"]}
                       for p, d in chapters.items()}}))
    if passed:
        atomic(run / "report_pool.md", "\n".join(report))
        return
    report += ["## Gate decision", "", "G1 and G2 were not run after the G0 failure. "
               "No selector was trained and no held-out metrics were computed.", ""]
    atomic(run / "report_validation.md", "\n".join(report))
    verdict = [
        "# Panel selection verdict", "", f"- **{header}**",
        "- **G1 and G2 were not reached.** The experiment stops at G0.",
        "", "**Recommendation (c): abandon this approach with the current candidate pool.** "
        f"It lacks a qualifying candidate for {all_['total']-all_['deterministic']:,} saved crops on validation. "
        "A selector cannot recover those crops, so the next experiment would need better candidate generation.",
        "", f"**Daily work.** The current pipeline needs {total_cost/len(chapters):.1f} edits per validation chapter "
        f"on average, or {strict_cost/len(chapters):.1f} with content-cut checks. "
        "A new-method estimate is unavailable because selection stopped at G0.",
        "", "**Fixture outcomes.** " + ", ".join(f"{r['id']} {r['outcome']}" for r in fixture) + ".",
        "", "**Biggest unknowns**", "",
        "1. The saved files cannot verify which crops received manual review.",
        "2. The OCR trace sees only areas inspected by the current rules, so some content cuts may be missed.",
        "3. Fixtures come from one series and can contain ambiguous focus boxes. Performance on held-out chapters is unknown.",
        "",
    ]
    atomic(run / "VERDICT.md", "\n".join(verdict))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args = parser.parse_args()
    if not args.run_id or Path(args.run_id).name != args.run_id or args.run_id.startswith("."):
        parser.error("Expected a single run directory name.")
    run = RUNS / args.run_id
    manifest = json.loads((run / "manifest.json").read_text())
    audit = json.loads((run / "series_equivalence.json").read_text())["series"]
    val = list(map(Path, json.loads(SPLIT.read_text())["val"]))
    expected = {p.parent.name for p in val} - {"Absolute Regression"}
    if not manifest.get("pilot_passed") or any(not audit.get(series, {}).get("passed") for series in expected):
        parser.error("Equivalence audit is incomplete or failed.")
    cfg = load_config()
    selected = {p: manifest["chapters"].get(str(p), {}) for p in val}
    if any(row.get("status") != "complete" for row in selected.values()):
        parser.error("Validation replay is incomplete.")
    chapters = {p: load_chapter(run, p, state, cfg) for p, state in selected.items()}
    fixtures = {}
    for n in (3, 5):
        p = Path(f"data/downloads/Absolute Regression/Episode {n}")
        fixtures[n] = load_chapter(run, p, manifest["chapters"][str(p)], cfg)
    write_report(run, chapters, fixtures, cfg, manifest)


if __name__ == "__main__":
    main()
