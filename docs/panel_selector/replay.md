# Phase 1 replay

From the repository root, set a run ID and run the pilot. Keep the same run ID for subsequent stages and run one stage at a time.

```sh
run_id=shadow-01
run_dir="$PWD/data/experiments/panel_selector/$run_id"
mkdir -p "$run_dir"
export YOLO_CONFIG_DIR="$run_dir/runtime"
.venv/bin/python -B -m tools.panel_selector.replay "$run_id" pilot > "$run_dir/pilot.log" 2>&1
```

The pilot compares the low-confidence-derived production stream against explicit production inference for each detector and window. It compares the final ordered boxes with the untouched detector at `e1fbf1d`, using the same canonical JSON serialization for both sides. It also reruns the shadow path from the window cache and checks the entire JSONL byte for byte. If production inference differs from the derived stream, use a new run ID with `--separate-production` on every stage. If the final outputs or repeated replay differ, stop.

After equivalence and a timing projection, launch the remaining stages in order. The commands can run in one background shell with separate stage logs.

```sh
.venv/bin/python -B -m tools.panel_selector.replay "$run_id" validation > "$run_dir/validation.log" 2>&1 &&
.venv/bin/python -B -m tools.panel_selector.replay "$run_id" training > "$run_dir/training.log" 2>&1 &&
.venv/bin/python -B -m tools.panel_selector.replay "$run_id" test-dump > "$run_dir/test-dump.log" 2>&1
```

The training stage adds 38 chapters across series to the two training fixture chapters. The test stage dumps candidates and does not load saved reviews or compute evaluation metrics.

Per-chapter JSONL files are under `chapters/<Series>/<Chapter>/`. Each line carries the run config hash. Window caches store post-NMS proposal geometry and confidence, without pixels. The low-confidence cap of 30 applies across both detectors per window, after the production stream is derived from the uncapped window results. The final row contains the production boxes in reading order. Trace events include the thresholds and metrics for panel geometry changes and drops. `OCR_LINE` records geometry and score from production OCR calls, so OCR coverage is limited to the parts of a strip the production rules inspected.

Re-running a stage skips completed chapters only if the source and output digest still match. A failed or interrupted chapter can reuse window caches. Code or configuration changes require a fresh run ID.

## Additional series and training selection

`tools.panel_selector.audit` watches for the first completed validation chapter from each series outside Absolute Regression. It verifies the stored replay digest and compares its final ordered box serialization against a CPU baseline rerun. On a difference it records the first differing box and terminates the bulk controller and worker. The live run keeps the training selection in a companion manifest so the audit and bulk worker never replace each other's manifest writes.
