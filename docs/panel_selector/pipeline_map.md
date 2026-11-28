# Bliss panel pipeline map

Phase 0, baseline `e1fbf1d`. Line numbers refer to the baseline. Files below are relative to the checkout. Reason codes name the observed operation and are reserved for a future trace.

## Artwork and saved boxes

- `main.py:32–35,112–127,263–268` uses `data/downloads/<Series>/<Chapter>/` as the chapter root. `renumber.py:7,10–12,25–31` discovers nonhidden, nonsymlink JPG, JPEG, PNG, and WebP files in natural filename order.
- `image_stitch.py:11–35,38–86` applies EXIF orientation and resizes to 720 pixels wide with Lanczos, stacking RGB rows in 14,000-row tiles. It writes a single PDF page capped at 14,000 PDF coordinate units in height, retaining the raster dimensions of the embedded tiles. The filename is `<chapter name truncated to 65 characters> - Image Strip[ (N)].pdf`.
- `panel_review.py:21–29,41–109,112–130` selects the highest numbered strip and maps it back to 720-wide strip pixels, accumulating page heights where needed. Detection opens it with `exact=True` (`main.py:384`), which prefers native tiles when their placement and dimensions match. The reader caches at most two decoded native tiles and returns the requested band. The fallback rasterizes a PDF clip.
- `panel_review.py:112–149` reads and atomically replaces `.bliss-panels.json`. The entire schema is `{"source":"<20 lowercase hex characters>","boxes":[[x1,y1,x2,y2],...]}`. The source token is the first 20 hex characters of SHA-256 over `<PDF filename>/<size in bytes>/<mtime in nanoseconds>`. Readers return boxes only if the token matches. The origin is the strip's top left. Coordinates are integer pixel edges, with exclusive right and bottom bounds for crops. Validation requires `0 <= x1 < x2 <= 720` and `0 <= y1 < y2 <= strip.height` (`main.py:276–278,403–416`); saves sort by top then left.
- `main.py:343–348,382–391,403–416` explains the label limitation. The first successful detection saves its final boxes to this file automatically, and Save Edits replaces them using the same schema. The file cannot establish whether anyone reviewed the boxes or which adjustments were made. Both fixture chapters fall in train. Their specified coordinate format matches the app's box convention.

## Detector inputs and seam rechecks

- `panel_detection.py:155–177` scans 2,400-row luminance bands. A row is eligible for a cut when every adjacent luminance difference is at most 25. Starting 1,000 rows after the last cut, it searches backward to 400 rows after the cut in five-row steps, then forward to the strip end in five-row steps. If neither search finds an eligible row, it finishes the scene at the strip end. Scene starts extend four rows upward and ends four downward where possible. Long scenes step by 6,000 rows, extending internal starts 200 rows upward and ends up to 6,200 rows from the nominal start, bounded by scene end plus four and strip height. Adjacent windows can thus overlap by up to 400 rows within a long scene, or eight rows at an ordinary scene cut.
- `panel_detection.py:209–251` loads the Manhwa and Manhua local YOLO checkpoints and runs them separately on each band on CPU. Checkpoint inspection confirmed both pass `imgsz=1280` to the predictor and each has one class. Installed Ultralytics 8.3.174 uses rectangular stride-aligned letterboxing, confidence 0.25, NMS IoU 0.70, class-aware NMS, and a 300-detection cap per image (`ultralytics/engine/model.py:542–543`, `ultralytics/cfg/default.yaml:16,50–63`, and `ultralytics/engine/predictor.py`). Result boxes are mapped to the input image before Bliss converts them into strip coordinates. The variable `raw` receives post-NMS boxes after coordinate normalization and seam admission. It cannot supply pre-NMS proposals by itself.
- `panel_detection.py:267–281` freezes the initial boxes by window. For adjacent windows, the upper fragment must end within 48 px of the upper window bottom, and the lower fragment must start within 48 px of the lower window top. Recheck if any pair shares at least 240 px horizontally. Rerun both YOLO models from the upper window's start minus 450 to the lower window's end plus 450, clipped to the strip. Admit a recheck box only if it covers at least 50% of at least one fragment on each side. Accepted boxes do not seed further rechecks.
- `panel_detection.py:180–230,253–265` runs D2 EfficientDet at coefficient 2 (768 input size per `models/animecv/object_detection/efficientdet_detector.py:30–31`), on windows up to 1,600 rows, stride 960, batch four, confidence 0.50 and NMS IoU 0.50 (`models/animecv/object_detection/face_detector.py:29–32`). The active app can accelerate D2 on MPS or CUDA, then decode and suppress on CPU. MPS was unavailable in this environment. D2 heads are converted to face regions by insetting each horizontal side by 10% of head width and moving the top down by 35% of head height (`panel_detection.py:37–43`). Bliss does not deduplicate D2 heads across windows.

## Panel geometry decisions

| Reason code | Location | Rule and threshold |
|---|---|---|
| `YOLO_POSTPROCESS` | `panel_detection.py:241` and installed Ultralytics NMS | Filter at confidence 0.25, suppress same-class overlaps at NMS IoU 0.70, and keep at most 300 boxes per model per window. This happens before Bliss can see `Results.boxes`. |
| `NORMALIZE_WINDOW_BOX` | `panel_detection.py:242–244` | Round each edge, add window top to y, and clip to x in [0,720] and y in [window top,window bottom]. |
| `DROP_DEGENERATE_YOLO_BOX` | `panel_detection.py:245–246` | Drop if width or height is at most zero. |
| `DROP_DEGENERATE_HEAD` | `panel_detection.py:259–264` | Drop if integer width or height is at most zero. |
| `DROP_HEAD_WINDOW_EDGE` | `panel_detection.py:259–264` | Drop if local head top is at most 3 px on an internal top edge or local head bottom is at least window height minus 3 px on an internal bottom edge. |
| `TRANSFORM_HEAD_TO_FACE` | `panel_detection.py:37–43` | Apply the 10% horizontal and 35% top insets above. A panel shows a face only if it fully contains the resulting face. |
| `DROP_SEAM_RECHECK_CANDIDATE` | `panel_detection.py:271–281` | Discard recheck candidate when either side has no fragment at least 50% covered. |
| `DROP_SAME_STYLE_OVERLAP` | `panel_detection.py:25–30,45–48` | Independently for each style, greedily keep boxes in descending area then confidence. Reject any positive intersection with an already kept box. |
| `COLLAPSE_CROSS_STYLE_MATCH` | `panel_detection.py:49–62` | Pair if all four absolute edge deltas are at most 10 px. Greedily take unused pairs in order of maximum delta, sum of deltas, then source indices. Keep the higher-confidence geometry, using Manhwa on a tie. No coordinate union. |
| `DROP_CROSS_STYLE_OVERLAP` | `panel_detection.py:25–30,63` | Greedily suppress positive intersections. Rank by contained face first, then area, then confidence. |
| `EXTEND_TOP_FOR_HEAD` | `panel_detection.py:65–80` | Requires an overlapping opposite-style rival, a head fully within the proposal's detector window, and a face within the proposal horizontally with face top above panel top and face bottom at or above panel bottom. Require `panel_top - face_bottom <= 0.25 * head_height` and no rival fully containing that face. Rank by absolute distance from panel top to face bottom, then descending head confidence, head top, face top. New top is max(head top, largest bottom coordinate among horizontally overlapping kept panels entirely above the original top), with zero as the default preceding bottom. Apply only if new top is at or above face top. |
| `DROP_SHORT_NO_FACE` | `panel_detection.py:81–82` | Drop after any extension if height is under 240 px and the panel contains no face. |
| `DROP_FRAGMENT_BUBBLE` | `panel_detection.py:120–127` | For face-free boxes, require at least 45% coverage of a bubble rectangle and estimated contour overlap at least 12% of panel area. Estimated overlap is shared rectangle area times contour area divided by bubble rectangle area. |
| `DROP_FRAGMENT_BLACK_TEXT` | `panel_detection.py:128–132` | At least 65% of pixels have maximum RGB channel at most 18, and OCR in the full-width context at the same y range finds at least two ASCII words of at least two letters. |
| `DROP_FRAGMENT_FLAT` | `panel_detection.py:133–136` | 90th percentile of per-row grayscale standard deviation below 6 and Canny edge fraction below 0.012. Canny thresholds are 45 and 100. |
| `DROP_FRAGMENT_WHITE` | `panel_detection.py:137–141` | At least 86% of pixels have minimum RGB channel at least 238, at most 7.5% have minimum channel below 220, and edge fraction is below 0.027. |
| `DROP_FRAGMENT_WARM_ON_WHITE` | `panel_detection.py:142–146` | White fraction above 55%, grayscale at least 235 in over 60% of pixels, edge fraction below 0.06, and foreground (minimum RGB below 220) present. At least 70% of foreground must meet R−B > 20, R−G > 7, G−B > 7, R ≥ 75. |
| `DROP_FRAGMENT_CUT_BUBBLE` | `panel_detection.py:147–150` | Height at most 360, white fraction at least 40%, and a bubble that straddles the panel top, ends strictly above the panel bottom, and has at least 30% of its rectangle covered by the panel. |

Fragment checks short-circuit in table order and are bypassed for boxes that contain a face. The result is sorted by top then left (`panel_detection.py:120–152`). There is no text-driven geometry trim in the current pipeline.

## OCR and bubble admission

`panel_detection.py:84–118,128–132,230` uses RapidOCR with classification disabled for these calls, two intra-op threads, and one inter-op thread. Its installed config defaults to recognition score 0.50, with a downstream Bliss cutoff of 0.45 on returned lines. The app consumes text for its ASCII heuristics and discards line geometry. It only calls OCR on selected patches and dark-box context, so a shadow trace of those calls would have partial text-line coverage.

| Reason code | Bubble preprocessing threshold |
|---|---|
| `SKIP_BUBBLE_BAND` | Scan up to 2,800 rows at stride 2,400, only if the band intersects the y interval of a face-free panel. |
| `REJECT_BUBBLE_CONTOUR` | Find contours on masks of maximum RGB ≤32 (dark) or minimum RGB ≥227 (light). Require width 100–710 px, height 45–650 px, height/width 0.23–1.8, contour area at least 55% of its rectangle, strictly inside the band and strip edges, and positive intersection with a face-free panel. |
| `REJECT_BUBBLE_LOW_INK` | Invert dark patches, mask outside the contour to white, and reject if fewer than 0.4% of inside pixels have gray below 120. |
| `REJECT_BUBBLE_LOW_TEXT` | Pad the patch with 10 white pixels on each edge. Require at least four total letters across recognized ASCII words of at least two letters. |

## Existing split and verification

The existing split is `data/panel-training/split.json`, with repository-relative paths grouped under `train`, `val`, and `test`. `data/panel-training/trial.py:39–58` records its original provenance. Read the split file directly. The original trial script rewrites it and also performs model work.

Phase 0 verified 161/20/20 memberships with no duplicates. Read-only source checks found 161 matching training reviews with 14,159 saved boxes and 20 matching validation reviews with 1,833 saved boxes. Only membership metadata was read for the held-out split. The 1,812 held-out boxes and detector-only comparison are figures supplied in the brief.

To recheck split counts from the repo root:

```sh
.venv/bin/python -B -c 'import json; from pathlib import Path; s=json.loads(Path("data/panel-training/split.json").read_text()); print({k:len(v) for k,v in s.items()})'
```

## Replay decisions

- `yolo_received` records the production post-NMS results (confidence 0.25, IoU 0.70, max_det 300), before Bliss coordinate normalization or seam admission. `yolo_lowconf` uses the same models, windows, seam geometry and NMS IoU at confidence 0.05 with a higher inference max_det and a top-30 cap per window. Confidence 0.01 is reserved for a later ablation. Derive production results from the uncapped low-confidence inference only if equivalence holds. Cache identity includes all inference parameters, window parameters, artwork identity and weight hashes. Pre-NMS tensor decoding is deferred.
- Trace features apply only to candidates that entered the production selection pipeline. Below-threshold candidates have `entered_pipeline=false` and null trace features. G0 will report final, +received, +lowconf, and +deterministic recall cumulatively, and exclusive supply by tier.
- Store boxes, features, reports and manifests permanently. Diagnostic JPEGs are a disposable cache rendered on demand via `report --render` from failures and their stored geometry, with a 50 MB validation cap and a 500 MB overall least-recently-used cap. Log cache size. The metrics survive cache deletion. Full-strip image caches, per-window pixel dumps and image datasets remain forbidden.

## Limits

- The chapter schema cannot independently verify manual review or reconstruct edit intent.
- The effective tensor dimensions vary by window because of rectangular letterboxing. Phase 0 did not perform inference, measure replay time, or establish CPU replay equivalence.
