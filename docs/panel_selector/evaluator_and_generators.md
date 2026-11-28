# Evaluator and deterministic candidates

Run the evaluator's synthetic cases from the repository root:

```sh
.venv/bin/python -B -m unittest tools.panel_selector.test_evaluator
```

The evaluator is a pure function. Thresholds are in `tools/panel_selector/evaluator.json` and included in its return value. Matched pairs are assigned before split detection. A split or merge consumes the boxes it explains so fix actions are charged once. The `shifted` subtype means equal-size boxes translated across the artwork when both area tolerances fail. Strict mode charges one fix when a geometrically correct match newly cuts a face or OCR line. Production OCR is sparse, so this diagnostic depends on which regions were scanned.

Generate candidates on a completed training or validation chapter:

```sh
.venv/bin/python -B -m tools.panel_selector.generators shadow-01 'data/downloads/Absolute Regression/Episode 5'
```

The generator uses row and column profiles, dark frame lines, and optional OCR-edge trims. Runs continue across strip-read boundaries. It reads artwork in bounded row bands and stores candidate geometry and source tags in the replay chapter's `deterministic.json`. Alternatives share group IDs. The candidate cap is enforced per 1,000-row bucket based on box top. The command reuses completed output when replay and generator hashes match. The generator command excludes held-out chapters.
