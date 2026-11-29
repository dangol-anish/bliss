# Bliss

A local macOS and Windows workspace for making manhwa recap videos. Downloader saves chapter images from Webtoon and Weeb Central series links.

## Setup

Requires Python 3.11, uv, Node.js, npm, and FFmpeg.

```sh
uv sync --locked
npm ci
npm run build
```

On Windows, run the setup commands in PowerShell and make sure both `ffmpeg` and `ffprobe` are on PATH. Build the frontend after pulling from GitHub.

## Local preview

```sh
uv run --locked uvicorn main:app --host 127.0.0.1 --port 8000
```

Open [Bliss](http://127.0.0.1:8000/) in your browser. Paste a series link and optionally enter the first and last chapter positions to download, counting from 1. Blank positions select the first or last available chapter. Images are saved under `data/downloads/` in numbered reading order within each chapter folder.

Use `npm run dev:css` to rebuild CSS as you edit the frontend. The frontend uses shadcn/ui components, Tailwind, and JavaScript for the downloader. Run `npm run build:js` after editing frontend scripts or components. The backend uses FastAPI and Uvicorn.

Runtime assets live in one `assets/` folder, including panel models, brand media, the sidebar logo, and the Episode 1 sound. Chapter downloads, crops, narration, and renders remain in `data/`; they are user library/output, not app assets. See `assets/README.md` for the local transfer bundle.

## Panel review

Install the detection extra with `uv sync --locked --extra detection`. Then restore the panel model bundle into `assets/`. Bliss expects:

```text
assets/models/
  Manhwa Style.pt
  Manhua Style.pt
  character-face-efficientdet-c2.pth
  animecv/
  bounding_box/
```

The `animecv` folder includes its matching EfficientDet code. The local transfer archive is `assets/models.zip`; extract it into `assets/` so its `models/` folder lands at `assets/models/`. When transferring Bliss, copy the complete `assets/` folder alongside the GitHub checkout. The local model bundle is excluded from Git; copy the `assets/` folder separately because it contains large model files. Both YOLO panel models run on CPU. D2 uses Metal on supported Macs and CUDA on Windows when CUDA-enabled PyTorch detects an NVIDIA GPU. D2 falls back to CPU if acceleration is unavailable or fails.

For NVIDIA acceleration on Windows, run the detector setup first, then install the matching CUDA build into the project environment. For example, for a driver and GPU that support CUDA 12.8:

```powershell
uv sync --locked --extra detection
uv pip install --reinstall --no-deps torch==2.7.1 torchvision==0.22.1 --index-url https://download.pytorch.org/whl/cu128
.venv\Scripts\python.exe -c "import torch; print(torch.cuda.is_available())"
uv run --no-sync uvicorn main:app --host 127.0.0.1 --port 8000
```

Use the no-sync launch command after installing the CUDA wheels so the locked setup does not replace them.

After stitching, open **Panels**, choose a series and chapter, and click **Detect Panels**. Click a box, drag it or any handle to adjust it, and use **Delete** or **Undo** as needed. Save Edits keeps the reviewed geometry with the stitched chapter. Panel IDs follow top-to-bottom reading order with left-to-right ordering for boxes at the same height.

## Narration

Open **Narration** after saving a split. In Chrome or Brave, load the folder from **Open Extension Folder** as an unpacked extension from the browser's Extensions page. Open Google AI Studio in that browser, sign in, and use **Get Pairing Code** in Bliss to connect the AI Studio tab through the Bliss Narration extension popup.

Select a chapter and choose **Start Narration** to send its saved images to AI Studio in batches. Bliss validates each JSON response and saves the story checkpoint automatically when all batches for the chapter finish. In Batch mode it then starts the next chapter. An error pauses the queue and plays a system alert. The story library is stored at `~/Library/Application Support/Bliss/Story/story.sqlite3`, outside the downloaded chapters. On Windows it lives under `%LOCALAPPDATA%\Bliss\Story\story.sqlite3`. Bliss uses the latest saved checkpoint before the selected chapter to build its prompt. A local test installation can set `BLISS_STORY_LIBRARY` to a separate directory.

### Preview

Install FFmpeg (including ffprobe), then open **Preview** and select a chapter with a saved narration checkpoint. **Generate Preview** uses Edge TTS online for Steffan at 1.2× and saves the voiceover and word timings locally for reuse. Play the resulting MP4 in Bliss or choose **Download** to save a copy.

Episode 1 opens with [Bell Notification by ALEXIS_GAMING_CAM](https://pixabay.com/sound-effects/film-special-effects-bell-notification-337658/), under the Pixabay Content License. It lives at `assets/audio/episode-one-bell.mp3`; copy the `assets/` folder when moving Bliss to another computer.

## Shorts

Once narration is saved, open **Shorts**, choose a series and chapter range, and click **Generate Short**. Connect the Bliss Narration extension to AI Studio first. Gemini picks one story from the saved narration and writes it against the selected panel crops. Bliss validates the cut cues, renders a 9:16 preview with Steffan at 1.2×, and adds the bundled subscribe animation. Review the script and cues in Bliss, then use **Download** to save the MP4.
