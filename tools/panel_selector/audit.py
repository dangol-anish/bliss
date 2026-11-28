"""Check one completed validation chapter per additional series against the baseline."""
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from time import perf_counter, sleep
from unittest.mock import patch

from panel_review import open_strip
from tools.panel_selector.replay import (
    MODELS, ROOT, RUNS, SPLIT, atomic, baseline_module, encode, seed, selected,
)


def stop_bulk(run_id):
    listing = subprocess.check_output(["ps", "-axo", "pid=,command="], text=True)
    controller = f"/{run_id}/continue_after_pilot.py"
    worker = f"-m tools.panel_selector.replay {run_id} "
    for marker in (controller, worker):
        for line in listing.splitlines():
            pid, _, command = line.strip().partition(" ")
            if marker in command and int(pid) != os.getpid():
                try:
                    os.kill(int(pid), signal.SIGTERM)
                except ProcessLookupError:
                    pass


def first_difference(expected, observed):
    for index in range(max(len(expected), len(observed))):
        a = expected[index] if index < len(expected) else None
        b = observed[index] if index < len(observed) else None
        if a != b:
            return {"index": index, "baseline": a, "replay": b}
    return None


def main(run_id):
    run = RUNS / run_id
    path = run / "series_equivalence.json"
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    results = json.loads(path.read_text()) if path.exists() else {
        "config_hash": manifest["config_hash"], "series": {},
    }
    split = {name: list(map(Path, items)) for name, items in json.loads(SPLIT.read_text()).items()}
    training = selected(split, "training", 38)
    fixtures = [p for p in selected(split, "validation", 38) if p in split["train"]]
    selection = [{"chapter": str(p), "series": p.parent.name, "fixture": p in fixtures}
                 for p in [*fixtures, *training]]
    atomic(run / "training_selection_manifest.json", encode({
        "config_hash": manifest["config_hash"], "training_selection": selection,
    }))
    validation = [p for p in split["val"] if p.parent.name != "Absolute Regression"]
    pending = {p.parent.name for p in validation} - results["series"].keys()
    baseline = baseline_module()
    while pending:
        manifest = json.loads(manifest_path.read_text())
        for chapter in validation:
            series = chapter.parent.name
            state = manifest["chapters"].get(str(chapter), {})
            if series not in pending or state.get("status") != "complete":
                continue
            start = perf_counter()
            output = run / "chapters" / chapter.relative_to("data/downloads") / "candidates.jsonl"
            payload = output.read_bytes()
            if hashlib.sha256(payload).hexdigest() != state["output_sha256"]:
                raise RuntimeError(f"Replay digest mismatch for {chapter}")
            final = next(row["boxes"] for row in map(json.loads, payload.splitlines()) if row["reason"] == "FINAL")
            seed()
            # The signal-capable host can expose MPS to the baseline. Match the
            # CPU-only device availability of the sandboxed bulk worker.
            with (patch("torch.backends.mps.is_available", return_value=False),
                  patch("torch.cuda.is_available", return_value=False),
                  open_strip(ROOT / chapter, state["source"], exact=True) as (strip, _)):
                original = baseline["detect_panels"](strip, MODELS, lambda _: None)
            same = encode(original) == encode(final)
            record = {"chapter": str(chapter), "passed": same, "seconds": perf_counter()-start,
                      "baseline_boxes": len(original), "replay_boxes": len(final)}
            if not same:
                record["first_difference"] = first_difference(json.loads(encode(original)), final)
            results["series"][series] = record
            atomic(path, encode(results))
            print(encode(record), flush=True)
            if not same:
                stop_bulk(run_id)
                sys.exit("Equivalence failed. Sent termination to the bulk controller and worker.")
            pending.remove(series)
        if pending:
            sleep(30)


if __name__ == "__main__":
    main(sys.argv[1])
