"""Build geometric shadow candidates from bounded strip reads."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path

import numpy as np

from image_stitch import PAGE_WIDTH
from panel_review import open_strip
from tools.panel_selector.evaluator import relation
from tools.panel_selector.replay import ROOT, RUNS, SPLIT, atomic, digest, encode, file_hash


def runs(mask):
    boundaries = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return list(zip(boundaries[::2].tolist(), boundaries[1::2].tolist()))


def row_bands(start, end, size):
    for top in range(start, end, size):
        yield top, min(top+size, end)


def gray_band(strip, top, bottom):
    with closing(strip.image(top, bottom)) as image, closing(image.convert("L")) as gray:
        return np.array(gray)


def gutters(strip, cfg):
    blank = np.zeros(strip.height, dtype=bool)
    background = np.zeros(strip.height, dtype=np.uint8)
    tol = cfg["background_tolerance"]
    for top, bottom in row_bands(0, strip.height, cfg["band_rows"]):
        pixels = gray_band(strip, top, bottom)
        white = np.mean(pixels >= 255-tol, axis=1)
        black = np.mean(pixels <= tol, axis=1)
        blank[top:bottom] = ((np.maximum(white, black) >= cfg["background_fraction"])
                             & (pixels.std(axis=1) <= cfg["row_std"]))
        background[top:bottom] = np.where(white >= black, 255, 0)
    return [(a, b, int(np.median(background[a:b]))) for a, b in runs(blank)
            if b-a >= cfg["min_gutter"]]


def gutter_regions(strip, cfg):
    previous = (0, 0, None)
    for gutter in [*gutters(strip, cfg), (strip.height, strip.height, None)]:
        top, bottom = previous[1], gutter[0]
        background_options = [color for color in (previous[2], gutter[2]) if color is not None]
        previous = gutter
        if bottom-top < cfg["min_extent"]:
            continue
        col = {color: np.zeros(PAGE_WIDTH, dtype=int) for color in set(background_options or [0, 255])}
        for a, b in row_bands(top, bottom, cfg["band_rows"]):
            pixels = gray_band(strip, a, b)
            for color, counts in col.items():
                counts += np.count_nonzero(np.abs(pixels.astype(np.int16)-color) > cfg["background_tolerance"], axis=0)
        color = min(col, key=lambda x: (col[x][:12].sum()+col[x][-12:].sum(), -x))
        active = np.flatnonzero(col[color] >= cfg["column_foreground"]*(bottom-top))
        if active.size and active[-1]-active[0]+1 >= cfg["min_extent"]:
            yield int(active[0]), top, int(active[-1])+1, bottom


def longest(mask):
    longest_run = np.zeros(mask.shape[0], dtype=int)
    current = np.zeros_like(longest_run)
    for column in mask.T:
        current = np.where(column, current + 1, 0)
        np.maximum(longest_run, current, out=longest_run)
    return longest_run


def frame_variants(strip, box, cfg):
    x1, y1, x2, y2 = box
    width, height = x2-x1, y2-y1
    horizontal = []
    vertical = np.zeros(width, dtype=int)
    current = np.zeros(width, dtype=int)
    for top, bottom in row_bands(y1, y2, cfg["band_rows"]):
        mask = gray_band(strip, top, bottom)[:, x1:x2] <= cfg["dark_max"]
        horizontal.extend((longest(mask) >= cfg["line_fraction"]*width).tolist())
        # Carry vertical runs across read boundaries so seams do not truncate lines.
        for row in mask:
            current = np.where(row, current+1, 0)
            np.maximum(vertical, current, out=vertical)
    thick_min, thick_max = cfg["line_thickness"]
    hlines = [(a+y1, b+y1) for a, b in runs(horizontal) if thick_min <= b-a <= thick_max]
    vlines = [(a+x1, b+x1) for a, b in runs(vertical >= cfg["line_fraction"]*height)
              if thick_min <= b-a <= thick_max]
    if len(hlines) < 2 or len(vlines) < 2:
        return
    for inset in cfg["frame_insets"]:
        candidate = (vlines[0][0]+inset, hlines[0][0]+inset,
                     vlines[-1][1]-inset, hlines[-1][1]-inset)
        if min(candidate[2]-candidate[0], candidate[3]-candidate[1]) >= cfg["min_extent"]:
            yield candidate


def text_variants(box, lines, cfg):
    x1, y1, x2, y2 = box
    radius = (y2-y1)*cfg["text_edge_fraction"]
    spans = sorted((top, bottom) for left, top, right, bottom in lines
                   if x1 < right and left < x2 and y1 < bottom and top < y2)
    clusters = []
    for top, bottom in spans:
        if clusters and top <= clusters[-1][1] + cfg["text_gap"]:
            clusters[-1][1] = max(bottom, clusters[-1][1])
        else:
            clusters.append([top, bottom])
    top = max((b for a, b in clusters if a <= y1+radius and b <= y1+2*radius), default=y1)
    bottom = min((a for a, b in clusters if b >= y2-radius and a >= y2-2*radius), default=y2)
    for first, last in dict.fromkeys([(top, y2), (y1, bottom), (top, bottom)]):
        candidate = (x1, int(np.ceil(first)), x2, int(np.floor(last)))
        if candidate != box and candidate[3]-candidate[1] >= cfg["min_extent"]:
            yield candidate


def generate(strip, cfg, *, text_lines=(), seeds=()):
    variants = []
    regions = list(gutter_regions(strip, cfg))
    gutter_count = len(regions)
    for group, box in enumerate(dict.fromkeys([*regions, *map(tuple, seeds)])):
        is_gutter = group < gutter_count
        frame = list(frame_variants(strip, box, cfg)) if is_gutter else []
        options = [(item, "frame") for item in frame]
        if is_gutter:
            options.append((box, "gutter"))
        if cfg["text_trim"]:
            options.extend((item, "text_trim") for base in [box, *frame]
                           for item in text_variants(base, text_lines, cfg))
        # Retain one representative per source first, then optional refinements.
        first = {}
        for item, tag in options:
            first.setdefault(tag, (item, tag))
        ranked = list(first.values()) + [row for row in options if row not in first.values()]
        accepted = []
        for item, tag in ranked:
            duplicate = next((row for row in accepted if relation(row["box"], item)["iou"] >= cfg["dedup_iou"]), None)
            if duplicate:
                duplicate["sources"].add(tag)
            elif len(accepted) < cfg["alternatives"]:
                accepted.append({"box": item, "sources": {tag}, "groups": {group}})
        variants.extend(accepted)
    counts = Counter()
    result = []
    for row in sorted(variants, key=lambda item: (item["box"][1], item["box"][0])):
        box = row["box"]
        bucket = box[1]//1000
        duplicate = next((prior for prior in result if prior["box"][3] > box[1]
                          and relation(prior["box"], box)["iou"] >= cfg["dedup_iou"]), None)
        if duplicate:
            duplicate["sources"].update(row["sources"])
            duplicate["groups"].update(row["groups"])
        elif counts[bucket] < cfg["candidates_per_1000"]:
            result.append(row)
            counts[bucket] += 1
    return [{"box": row["box"], "sources": sorted(row["sources"]), "groups": sorted(row["groups"])}
            for row in result]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("chapter", type=Path, help="Repository-relative path to one training or validation chapter")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_suffix(".json"))
    args = parser.parse_args()
    split = json.loads(SPLIT.read_text())
    if str(args.chapter) not in split["train"] + split["val"]:
        parser.error("Select a training or validation chapter.")
    if Path(args.run_id).name != args.run_id or args.run_id.startswith("."):
        parser.error("Expected a single run directory name.")
    run = RUNS / args.run_id
    chapter = run / "chapters" / args.chapter.relative_to("data/downloads")
    replay = chapter / "candidates.jsonl"
    manifest = json.loads((run/"manifest.json").read_text())
    state = manifest["chapters"].get(str(args.chapter), {})
    if state.get("status") != "complete" or not replay.exists() or file_hash(replay) != state["output_sha256"]:
        parser.error("Replay output is incomplete or has changed.")
    cfg = json.loads(args.config.read_text())
    identity = {"config": cfg, "generator_sha256": file_hash(Path(__file__)), "replay_sha256": file_hash(replay)}
    hash_value = digest(identity)
    output = chapter / "deterministic.json"
    if output.exists() and json.loads(output.read_text()).get("config_hash") == hash_value:
        return
    rows = [json.loads(line) for line in replay.read_text().splitlines()]
    lines = [row["box"] for row in rows if row["reason"] == "OCR_LINE"]
    seeds = [row["box"] for row in rows if row["reason"] in {"yolo_received", "yolo_lowconf"}
             and row["box"][0] < row["box"][2] and row["box"][1] < row["box"][3]]
    with open_strip(ROOT / args.chapter, state["source"], exact=True) as (strip, _):
        generated = generate(strip, cfg, text_lines=lines, seeds=seeds)
    atomic(output, encode({"config_hash": hash_value, **identity, "candidates": generated}))
    print(f"{args.chapter}: {len(generated)} deterministic candidates", flush=True)


if __name__ == "__main__":
    main()
