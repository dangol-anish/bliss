"""CPU-only, read-only panel replay. Run with python -m tools.panel_selector.replay."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import random
import subprocess
from tempfile import NamedTemporaryFile
from time import perf_counter
from datetime import datetime, timezone

import numpy as np
import torch

import panel_detection
from panel_review import latest_strip, open_strip, strip_source

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
RUNS = ROOT / "data/experiments/panel_selector"
SPLIT = ROOT / "data/panel-training/split.json"
BASELINE = "e1fbf1d"
PRODUCTION = {"conf": .25, "iou": .70, "max_det": 300}
LOWCONF = {"conf": .05, "iou": .70, "max_det": 1000}
POOL_CAP = 30


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return sha256(encode(value).encode()).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        return __import__("hashlib").file_digest(stream, "sha256").hexdigest()


def atomic(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def now():
    return datetime.now(timezone.utc).isoformat()


def baseline_module():
    source = subprocess.check_output(["git", "show", f"{BASELINE}:panel_detection.py"], cwd=ROOT)
    namespace = {}
    exec(compile(source, f"{BASELINE}:panel_detection.py", "exec"), namespace)
    return namespace


def seed():
    random.seed(42)
    np.random.seed(42)
    torch.manual_seed(42)


def predictions(model, image, settings):
    boxes = model.predict(image, device="cpu", verbose=False, **settings)[0].boxes
    return [[box, confidence] for box, confidence in zip(boxes.xyxy.tolist(), boxes.conf.tolist())]


def replay(run, chapter, config, config_hash, *, check_windows=False):
    seed()
    folder = ROOT / chapter
    artwork = latest_strip(folder)
    source = strip_source(artwork)
    stat = artwork.stat()
    artwork_key = [str(artwork), stat.st_size, stat.st_mtime_ns]
    events = []
    pool = {}
    mismatches = 0

    def trace(reason, **fields):
        events.append({"reason": reason, **fields})

    def get_proposals(strip, model, style, bounds, window, kind):
        nonlocal mismatches
        identity = {
            "artwork": artwork_key, "bounds": list(bounds), "window": window, "kind": kind,
            "style": style, "weights": config["weights"], "lowconf": LOWCONF,
            "production": PRODUCTION, "code": config["code"], "runtime": config["runtime"],
            "config_hash": config_hash,
        }
        key = digest(identity)
        path = run / "window_cache" / chapter.relative_to("data/downloads") / f"{key}.json"
        if path.is_file():
            cached = json.loads(path.read_text())
            if cached["config_hash"] != config_hash:
                raise ValueError(f"Stale window cache: {path}")
        else:
            cached = {"config_hash": config_hash, "low": predictions(model, strip.image(*bounds), LOWCONF)}
        low = cached["low"]
        derived = [row for row in low if row[1] >= PRODUCTION["conf"]][:PRODUCTION["max_det"]]
        if (check_windows or config["separate_production"]) and "production" not in cached:
            cached["production"] = predictions(model, strip.image(*bounds), PRODUCTION)
        if not path.exists() or check_windows or config["separate_production"]:
            atomic(path, encode(cached))
        production = cached.get("production", derived)
        mismatches += production != derived
        top, bottom = bounds
        rows = pool.setdefault((window, kind), [])
        for (x1, y1, x2, y2), confidence in low:
            box = (max(0, round(x1)), max(top, round(y1)+top),
                   min(panel_detection.PAGE_WIDTH, round(x2)), min(bottom, round(y2)+top))
            rows.append({"box": box, "detector_box": (x1, y1+top, x2, y2+top),
                         "confidence": confidence, "style": style, "window": window, "kind": kind,
                         "bounds": bounds, "received": [[x1, y1, x2, y2], confidence] in production})
        return production

    with open_strip(folder, source, exact=True) as (strip, _):
        boxes = panel_detection.detect_panels(strip, MODELS, lambda _: None,
                                              trace=trace, proposals=get_proposals)

    entered = {tuple(row["candidate"][0]) + tuple(row["candidate"][1:3]) + tuple(row["candidate"][3])
               for row in events if row["reason"] == "ENTER_PIPELINE"}
    for row in events:
        if row["reason"] == "yolo_received":
            key = (*row["box"], row["confidence"], row["style"], *row["bounds"])
            row["entered_pipeline"] = key in entered
    for rows in pool.values():
        for row in sorted(rows, key=lambda item: -item["confidence"])[:POOL_CAP]:
            key = (*row["box"], row["confidence"], row["style"], *row["bounds"])
            row["entered_pipeline"] = row.pop("received") and key in entered
            if not row["entered_pipeline"]:
                row["trace_features"] = None
            trace("yolo_lowconf", **row)
    trace("FINAL", boxes=boxes)
    if strip_source(artwork) != source or latest_strip(folder) != artwork:
        raise ValueError(f"Artwork changed during replay: {chapter}")
    payload = "".join(encode({"config_hash": config_hash, **row}) + "\n" for row in events)
    return source, boxes, payload, mismatches


def selected(split, stage, limit):
    fixtures = [Path(f"data/downloads/Absolute Regression/Episode {n}") for n in (3, 5)]
    if stage == "pilot":
        return [*fixtures, split["val"][0]]
    if stage == "validation":
        return list(dict.fromkeys([*split["val"], *fixtures]))
    if stage == "test-dump":
        return split["test"]
    by_series = {}
    for path in split["train"]:
        if path not in fixtures:
            by_series.setdefault(path.parent, []).append(path)
    return [paths[index] for index in range(max(map(len, by_series.values())))
            for paths in by_series.values() if index < len(paths)][:limit]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("stage", choices=["pilot", "validation", "training", "test-dump"])
    parser.add_argument("--train-limit", type=int, default=38, help="New chapters beyond the two fixtures")
    parser.add_argument("--separate-production", action="store_true")
    args = parser.parse_args()
    if not args.run_id or Path(args.run_id).name != args.run_id or args.run_id.startswith("."):
        parser.error("run_id must be a single directory name")
    run = RUNS / args.run_id
    code = {str(path.relative_to(ROOT)): file_hash(path) for path in (
        Path(__file__), ROOT / "panel_detection.py", ROOT / "panel_review.py", ROOT / "image_stitch.py"
    )}
    weights = {path.name: file_hash(path) for path in sorted(MODELS.glob("*")) if path.suffix in (".pt", ".pth")}
    config = {"baseline": BASELINE, "code": code, "weights": weights, "production": PRODUCTION,
              "lowconf": LOWCONF, "pool_cap": POOL_CAP, "seed": 42,
              "runtime": {name: version(name) for name in ("ultralytics", "torch", "rapidocr-onnxruntime", "pymupdf")},
              "separate_production": args.separate_production, "split": file_hash(SPLIT)}
    config_hash = digest(config)
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {
        "config_hash": config_hash, "config": config, "created_at": now(), "chapters": {},
    }
    if manifest["config_hash"] != config_hash:
        parser.error("Run config or code changed. Use a new run_id.")
    split = {key: list(map(Path, items)) for key, items in json.loads(SPLIT.read_text()).items()}
    if args.stage != "pilot" and not manifest.get("pilot_passed"):
        parser.error("Complete the pilot equivalence check first.")
    if args.stage in ("training", "test-dump"):
        required = selected(split, "validation", args.train_limit)
        if args.stage == "test-dump":
            required += selected(split, "training", args.train_limit)
        if any(manifest["chapters"].get(str(path), {}).get("status") != "complete" for path in required):
            parser.error("Finish the preceding stage first.")

    if torch.backends.mps.is_available() or torch.cuda.is_available():
        parser.error("Accelerated D2 is available. This replay requires a CPU-only runtime for baseline equivalence.")
    baseline = baseline_module() if args.stage == "pilot" else None
    for chapter in selected(split, args.stage, args.train_limit):
        start = perf_counter()
        chapter_key = str(chapter)
        output = run / "chapters" / chapter.relative_to("data/downloads") / "candidates.jsonl"
        prior = manifest["chapters"].get(chapter_key, {})
        source = strip_source(latest_strip(ROOT / chapter))
        if (prior.get("status") == "complete" and prior.get("source") == source
                and output.is_file() and prior.get("output_sha256") == file_hash(output)
                and (not baseline or prior.get("equivalence"))):
            print(f"skip {chapter} ({prior['seconds']:.1f}s on previous run)", flush=True)
            continue
        record = {"status": "running", "started_at": now(), "source": source, "config_hash": config_hash}
        manifest["chapters"][chapter_key] = record
        atomic(manifest_path, encode(manifest))
        try:
            source, boxes, payload, mismatches = replay(run, chapter, config, config_hash, check_windows=bool(baseline))
            if baseline:
                if mismatches and not args.separate_production:
                    raise RuntimeError(f"{mismatches} window/style mismatches. Retry with --separate-production and a new run_id.")
                seed()
                with open_strip(ROOT / chapter, source, exact=True) as (strip, _):
                    original = baseline["detect_panels"](strip, MODELS, lambda _: None)
                if encode(original) != encode(boxes):
                    raise RuntimeError("Replay final boxes differ from the untouched baseline.")
                _, _, repeat, _ = replay(run, chapter, config, config_hash, check_windows=True)
                if payload != repeat:
                    raise RuntimeError("Repeated replay JSONL differs from the first replay.")
            atomic(output, payload)
            record.update(status="complete", output_sha256=file_hash(output), seconds=perf_counter()-start,
                          completed_at=now(), equivalence=bool(baseline), window_mismatches=mismatches,
                          final_boxes=len(boxes))
        except Exception as error:
            record.update(status="failed", completed_at=now(), error=str(error))
            raise
        finally:
            atomic(manifest_path, encode(manifest))
        print(f"{chapter}: {len(boxes)} final boxes, {record['seconds']:.1f}s, "
              f"{mismatches} window/style mismatches", flush=True)
    if baseline:
        manifest["pilot_passed"] = True
        atomic(manifest_path, encode(manifest))


if __name__ == "__main__":
    main()
