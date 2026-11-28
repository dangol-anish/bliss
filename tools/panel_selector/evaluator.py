"""Score chapter geometry without reading artwork or saved reviews."""
from collections import Counter
from dataclasses import asdict, dataclass
import json
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment


@dataclass(frozen=True)
class Config:
    pair_iou: float
    pair_coverage: float
    pair_purity: float
    match_iou: float
    correct_coverage: float
    correct_purity: float
    split_fragment_purity: float
    split_union_coverage: float
    merge_coverage: float


def load_config(path=Path(__file__).with_suffix(".json")):
    return Config(**json.loads(path.read_text()))


def intersection(a, b):
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def area(box):
    return max(0, box[2]-box[0]) * max(0, box[3]-box[1])


def relation(saved, predicted):
    shared = area(intersection(saved, predicted))
    a, b = area(saved), area(predicted)
    if not a or not b:
        raise ValueError("Expected boxes with positive width and height")
    return {
        "cov": shared/a, "pur": shared/b, "iou": shared/(a+b-shared),
        "offsets": [p-s for s, p in zip(saved, predicted)],
    }


def union_area(boxes):
    xs = sorted({x for box in boxes for x in (box[0], box[2])})
    total = 0
    for left, right in zip(xs, xs[1:]):
        intervals = sorted((y1, y2) for x1, y1, x2, y2 in boxes if x1 <= left < x2)
        end = 0
        for index, (top, bottom) in enumerate(intervals):
            total += (right-left) * max(0, bottom - (max(top, end) if index else top))
            end = max(end, bottom) if index else bottom
    return total


def cut_sides(box, content):
    if not area(intersection(box, content)):
        return set()
    return {i for i, edge in enumerate(box) if content[i % 2] < edge < content[i % 2+2]}


def new_content_cuts(saved, predicted, boxes):
    return [index for index, content in enumerate(boxes)
            if cut_sides(predicted, content) and not cut_sides(saved, content)]


def subtype(metrics, cfg):
    small = metrics["cov"] < cfg.correct_coverage
    big = metrics["pur"] < cfg.correct_purity
    if small and big:
        dx1, dy1, dx2, dy2 = metrics["offsets"]
        return "shifted" if (dx1, dy1) == (dx2, dy2) else "both"
    if small:
        return "too_small"
    if big:
        return "too_big"
    return None


def totals(events, strict):
    counts = Counter()
    subtypes = Counter()
    cost = 0
    for event in events:
        kind, fix = event["category"], event["cost"]
        if strict and kind == "correct" and (event["face_cuts"] or event["text_cuts"]):
            kind, fix = "near_but_wrong", 1
            subtypes["content_cut"] += 1
        if event.get("subtype"):
            subtypes[event["subtype"]] += 1
        counts[kind] += 1
        cost += fix
    return {**{key: counts[key] for key in ("correct", "near_but_wrong", "split", "missed", "merge", "wrong")},
            "near_subtypes": dict(subtypes), "fix_cost": cost, "zero_fix": cost == 0}


def score(saved, predicted, config, *, faces=(), text_lines=()):
    """Return matched pairs, remaining relations, and both fix-cost totals."""
    weights = np.zeros((len(saved), len(predicted)), dtype=float)
    pairs = {}
    for i, s in enumerate(saved):
        for j, p in enumerate(predicted):
            m = relation(s, p)
            if (m["iou"] >= config.pair_iou or m["cov"] >= config.pair_coverage
                    or m["pur"] >= config.pair_purity):
                pairs[i, j] = m
                if m["iou"] >= config.match_iou:
                    weights[i, j] = m["iou"]
    unused_saved, unused_predictions = set(range(len(saved))), set(range(len(predicted)))
    events = []
    for i, j in zip(*linear_sum_assignment(weights, maximize=True)):
        if not weights[i, j]:
            continue
        i, j = int(i), int(j)
        m = pairs[i, j]
        kind = subtype(m, config)
        events.append({"category": "near_but_wrong" if kind else "correct",
                       "cost": int(bool(kind)), "subtype": kind, "saved": [i], "predicted": [j],
                       "metrics": m, "face_cuts": new_content_cuts(saved[i], predicted[j], faces),
                       "text_cuts": new_content_cuts(saved[i], predicted[j], text_lines)})
        unused_saved.remove(i)
        unused_predictions.remove(j)
    for i in sorted(unused_saved):
        fragments = [j for j in sorted(unused_predictions)
                     if pairs.get((i, j), {}).get("pur", 0) >= config.split_fragment_purity]
        if len(fragments) >= 2:
            coverage = union_area([intersection(saved[i], predicted[j]) for j in fragments]) / area(saved[i])
            if coverage >= config.split_union_coverage:
                events.append({"category": "split", "cost": len(fragments), "saved": [i],
                               "predicted": fragments, "union_coverage": coverage})
                unused_saved.remove(i)
                unused_predictions.difference_update(fragments)
    for j in sorted(unused_predictions):
        merged = [i for i in sorted(unused_saved)
                  if pairs.get((i, j), {}).get("cov", 0) >= config.merge_coverage]
        if len(merged) >= 2:
            events.append({"category": "merge", "cost": len(merged), "saved": merged, "predicted": [j]})
            unused_saved.difference_update(merged)
            unused_predictions.remove(j)
    events.extend({"category": "missed", "cost": 1, "saved": [i], "predicted": []} for i in sorted(unused_saved))
    events.extend({"category": "wrong", "cost": 1, "saved": [], "predicted": [j]} for j in sorted(unused_predictions))
    return {"config": asdict(config), "saved_count": len(saved), "predicted_count": len(predicted),
            "events": events, "area_only": totals(events, False), "strict": totals(events, True)}
