# Bliss runtime assets

This folder holds app-owned runtime assets that are kept outside Git or shared across app branches. Downloaded chapters, crops, narration, and rendered videos stay in `data/`; they are user library/output, not app assets.

## Contents

- `audio/episode-one-bell.mp3` — opening sound used when generating the Episode 1 preview.
- `audio/shorts-bg-music.MP3` — music mixed into generated Shorts.
- `bliss-logo.png` — Bliss sidebar mark and favicon.
- `youtube-modern-subscribe-1920x1080.mp4` — subscribe animation composited onto every generated Short.
- `models/` — panel detection weights and their matching local Python runtime. `main.py` loads this through `app_assets.py`.
- `models.zip` — local transfer archive for the panel model folder. Extract it into this folder to restore `models/`.

The model weights, audio, logo, animation, and model archive are intentionally excluded from Git. To package the assets from the repository root, run `python -m zipfile -c Bliss-assets.zip assets`, then copy that ZIP beside the GitHub checkout. On Windows, run `Expand-Archive -LiteralPath .\Bliss-assets.zip -DestinationPath . -Force` from the checkout root. The archive contains the complete `assets/` tree, which places every file at the path Bliss expects. The nested `assets/models.zip` is an optional model-only restore archive. Install the Python detection dependencies and FFmpeg separately as described in the root README.
