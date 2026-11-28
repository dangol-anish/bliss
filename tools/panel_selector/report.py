"""Recreate disposable validation review images from stored score geometry."""
import argparse
from html import escape
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image, ImageDraw

from image_stitch import PAGE_WIDTH
from panel_review import open_strip
from tools.panel_selector.replay import ROOT, RUNS, atomic

COLORS = {"correct": "#26b85b", "near_but_wrong": "#ff8a24", "wrong": "#ef3d43",
          "missed": "#ffdf4a", "merge": "#42a5ff", "split": "#42a5ff"}
VALIDATION_LIMIT = 50_000_000
GLOBAL_LIMIT = 500_000_000
TILE_ROWS = 6000


def save_jpeg(image, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".jpg", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        image.save(temporary, format="JPEG", quality=80)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def outline(draw, box, color, *, dashed=False):
    if not dashed:
        draw.rectangle(box, outline=color, width=2)
        return
    x1, y1, x2, y2 = box
    for x in range(x1, x2, 12):
        for y in (y1, y2):
            draw.line((x, y, min(x+6, x2), y), fill=color, width=2)
    for y in range(y1, y2, 12):
        for x in (x1, x2):
            draw.line((x, y, x, min(y+6, y2)), fill=color, width=2)


def overlay(strip, chapter, output):
    width = PAGE_WIDTH//2
    columns = (strip.height+TILE_ROWS-1)//TILE_ROWS
    with Image.new("RGB", (width*columns, min((strip.height+1)//2, TILE_ROWS//2)), "#181818") as page:
        for column, top in enumerate(range(0, strip.height, TILE_ROWS)):
            bottom = min(top+TILE_ROWS, strip.height)
            with strip.image(top, bottom) as image:
                with image.resize((width, (bottom-top+1)//2), Image.Resampling.LANCZOS) as tile:
                    draw = ImageDraw.Draw(tile)
                    for event in chapter["events"]:
                        kind = event["category"]
                        for field, source in (("predicted", "final_boxes"), ("saved", "saved_boxes")):
                            if field == "saved" and kind not in {"missed", "merge", "split"}:
                                continue
                            for index in event[field]:
                                x1, y1, x2, y2 = chapter[source][index]
                                if y1 < bottom and top < y2:
                                    box = (x1//2, max(0, y1-top)//2, min(width-1, x2//2),
                                           min(tile.height-1, (y2-top)//2))
                                    outline(draw, box, COLORS[kind], dashed=kind == "missed")
                    page.paste(tile, (column*width, 0))
        save_jpeg(page, output)


def compare(strip, chapter, event, output):
    predicted = [chapter["final_boxes"][i] for i in event["predicted"]]
    saved = [chapter["saved_boxes"][i] for i in event["saved"]]
    bounds = predicted+saved
    x1 = max(0, min(b[0] for b in bounds)-30)
    x2 = min(PAGE_WIDTH, max(b[2] for b in bounds)+30)
    y1 = max(0, min(b[1] for b in bounds)-30)
    y2 = min(strip.height, max(b[3] for b in bounds)+30)
    # Tile an unusually tall comparison into JPEG-safe, source-resolution pages.
    paths = []
    for index, top in enumerate(range(y1, y2, TILE_ROWS), 1):
        bottom = min(top+TILE_ROWS, y2)
        with strip.image(top, bottom, x1, x2) as image:
            with Image.new("RGB", (image.width*2+8, image.height), "white") as page:
                draw = ImageDraw.Draw(page)
                for boxes, offset, color in ((predicted, 0, "red"), (saved, image.width+8, "yellow")):
                    page.paste(image, (offset, 0))
                    for a, b, c, d in boxes:
                        if b < bottom and top < d:
                            outline(draw, (a-x1+offset, max(b, top)-top,
                                          min(c-x1, image.width-1)+offset,
                                          min(d-top, image.height-1)), color)
                path = output.with_name(f"{output.stem}-{index}.jpg")
                save_jpeg(page, path)
                paths.append(path)
    return paths


def evict(root, limit):
    paths = sorted(root.rglob("*.jpg"), key=lambda p: p.stat().st_mtime_ns)
    total = sum(p.stat().st_size for p in paths)
    for path in paths:
        if total <= limit:
            break
        total -= path.stat().st_size
        path.unlink()
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--render", action="store_true", required=True)
    args = parser.parse_args()
    if not args.run_id or Path(args.run_id).name != args.run_id or args.run_id.startswith("."):
        parser.error("Expected a single run directory name.")
    run = RUNS / args.run_id
    data = json.loads((run/"validation_pool.json").read_text())
    manifest = json.loads((run/"manifest.json").read_text())
    cache = run / "diagnostic_cache" / data["config_hash"]
    entries = sorted(data["chapters"].items(), key=lambda row: -row[1]["area_only"]["fix_cost"])
    failures = sorted(((event["cost"], name, index) for name, chapter in entries
                       for index, event in enumerate(chapter["events"]) if event["cost"]), reverse=True)[:30]
    rendered = []
    for position, (name, chapter) in enumerate(entries, 1):
        if chapter["area_only"]["zero_fix"]:
            continue
        output = cache / str(position) / "overlay.jpg"
        with open_strip(ROOT / name, manifest["chapters"][name]["source"], exact=True) as (strip, _):
            if output.exists():
                os.utime(output)
            else:
                overlay(strip, chapter, output)
            crops = []
            for _, target, index in failures:
                if target == name:
                    crops.extend(compare(strip, chapter, chapter["events"][index],
                                         output.with_name(f"failure-{index}.jpg")))
        rendered.append((name, chapter["area_only"]["fix_cost"], [output, *crops]))
        evict(run/"diagnostic_cache", VALIDATION_LIMIT)
    overall = sum(p.stat().st_size for p in RUNS.glob("*/diagnostic_cache/**/*.jpg"))
    if overall > GLOBAL_LIMIT:
        paths = sorted(RUNS.glob("*/diagnostic_cache/**/*.jpg"), key=lambda p: p.stat().st_mtime_ns)
        for path in paths:
            if overall <= GLOBAL_LIMIT:
                break
            overall -= path.stat().st_size
            path.unlink()
    listing = ["<!doctype html><meta charset=utf-8><title>Bliss validation</title><h1>Bliss validation</h1><ol>"]
    for name, cost, images in rendered:
        links = " ".join(f'<a href="{path.relative_to(cache)}">{path.stem}</a>' for path in images if path.exists())
        listing.append(f"<li>{escape(name)} ({cost} fixes) {links}</li>")
    atomic(cache / "index.html", "\n".join([*listing, "</ol>"]))
    size = sum(p.stat().st_size for p in (run/"diagnostic_cache").rglob("*.jpg"))
    atomic(cache / "cache_size.json", json.dumps({"config_hash": data["config_hash"],
                                                  "validation_bytes": size, "overall_bytes": overall}))
    print(f"Validation cache {size:,} bytes. Overall cache {overall:,} bytes.")


if __name__ == "__main__":
    main()
