"""Render a vertical Short video from a saved Enzo WAV and Gemini panel cues."""
import json
import logging
import re
import shutil
import subprocess
import tempfile
import wave
from contextlib import ExitStack
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from PIL import Image, ImageDraw, ImageFont, ImageOps

from panel_review import latest_strip, open_strip, read_review
from recap_preview import FPS
from renumber import chapter_folder
from studio_bridge import local_request
import workflow_activity

SIZE = (1080, 1920)
PLAYBACK_SPEED = 1.2
# Let each panel appear just before its matching spoken cue.
PANEL_CUE_LEAD_SECONDS = 0.2
MOTION_START_SCALE = 1.035
MOTION_SCALE_PER_SECOND = 0.175
ROOT = Path(__file__).resolve().parent
AUDIO_ROOT = ROOT / "data" / "enzo_audio"
VIDEO_ROOT = ROOT / "data" / "short_videos"
router = APIRouter(prefix="/api/short-video")
_render_lock = Lock()


class RenderRequest(BaseModel):
    audio_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    series: str = Field(min_length=1, max_length=300)
    title: str = Field(min_length=1, max_length=200)
    beats: list[dict] = Field(min_length=1, max_length=80)


def _audio(audio_id):
    path = AUDIO_ROOT / f"{audio_id}.json"
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
        audio_path = AUDIO_ROOT / metadata["filename"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("The selected Enzo WAV is missing. Generate it again in Enzo Audio.") from None
    if audio_path.parent != AUDIO_ROOT or not audio_path.is_file() or audio_path.is_symlink():
        raise ValueError("The selected Enzo WAV is missing. Generate it again in Enzo Audio.")
    return metadata, audio_path


def _whisper_words(audio_path):
    cache = audio_path.with_name(f"{audio_path.stem}.words")
    if cache.is_file():
        try:
            words = json.loads(cache.read_text(encoding="utf-8"))
            if isinstance(words, list) and words:
                return words
        except (OSError, ValueError):
            cache.unlink(missing_ok=True)

    executable = shutil.which("whisper")
    if executable is None:
        candidate = Path.home() / "Library" / "Python" / "3.9" / "bin" / "whisper"
        if candidate.is_file():
            executable = str(candidate)
    if executable is None:
        return None

    try:
        with tempfile.TemporaryDirectory(prefix="bliss-whisper-") as temporary:
            subprocess.run([
                executable, str(audio_path), "--model", "tiny.en", "--language", "en",
                "--device", "cpu", "--fp16", "False", "--word_timestamps", "True",
                "--output_format", "json", "--output_dir", temporary,
                "--model_dir", str(Path.home() / ".cache" / "whisper"), "--verbose", "False",
            ], check=True, capture_output=True, text=True, timeout=300)
            result_path = Path(temporary) / f"{audio_path.stem}.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))
        words = [word for segment in result.get("segments", [])
                 for word in segment.get("words", [])
                 if isinstance(word, dict) and isinstance(word.get("word"), str)
                 and isinstance(word.get("start"), (int, float))]
        if not words:
            raise ValueError("Whisper returned no word timestamps.")
        cache.write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
        return words
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        logging.warning("Whisper could not timestamp the Enzo WAV: %s", exc)
        return None


def _align_words(script, words):
    characters = list(re.finditer(r"[^\W_]", script))
    spoken = [(char.lower(), float(word["start"]))
              for word in words for char in word["word"] if char.isalnum()]
    if not characters or not spoken:
        return None

    matcher = SequenceMatcher(None, [item.group().lower() for item in characters],
                              [char for char, _ in spoken], autojunk=False)
    if matcher.ratio() < 0.7:
        logging.warning("Whisper transcript only aligned %.0f%% with the narration; using beat timestamp estimates.",
                        matcher.ratio() * 100)
        return None

    aligned = [None] * len(characters)
    for tag, script_start, script_end, spoken_start, spoken_end in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(script_end - script_start):
                aligned[script_start + offset] = spoken[spoken_start + offset][1]
        elif tag == "replace" and spoken_start < spoken_end:
            script_span, spoken_span = script_end - script_start, spoken_end - spoken_start
            for offset in range(script_span):
                index = spoken_start + min(spoken_span - 1, offset * spoken_span // max(1, script_span))
                aligned[script_start + offset] = spoken[index][1]

    known = [index for index, value in enumerate(aligned) if value is not None]
    if not known:
        return None
    first = known[0]
    aligned[:first] = [aligned[first]] * first
    previous = first
    for following in known[1:]:
        gap = following - previous
        if gap > 1:
            start, finish = aligned[previous], aligned[following]
            for index in range(previous + 1, following):
                aligned[index] = start + (finish - start) * (index - previous) / gap
        previous = following
    aligned[previous + 1:] = [aligned[previous]] * (len(aligned) - previous - 1)
    return [match.start() for match in characters], aligned


def _timeline(beats, duration, audio_path):
    script_parts = []
    refs = []
    seen = set()
    beat_starts = []
    beat_offsets = []
    char_offset = 0
    for beat in beats:
        if not isinstance(beat, dict):
            raise ValueError("The selected Short contains an invalid narration beat. Rebuild it in Gemini Handoff.")
        narration = beat.get("narration")
        shots = beat.get("shots")
        if not isinstance(narration, str) or not narration.strip() or not isinstance(shots, list):
            raise ValueError("The selected Short is missing narration or panel cues. Rebuild it in Gemini Handoff.")
        line = narration.strip()
        timestamp = beat.get("timestamp", "")
        time_match = re.fullmatch(r"\[(\d{1,2}):(\d{2})\]", timestamp) if isinstance(timestamp, str) else None
        if not time_match:
            raise ValueError("The selected Short has an invalid beat timestamp. Rebuild it in Gemini Handoff.")
        beat_start = int(time_match.group(1)) * 60 + int(time_match.group(2))
        if beat_starts and beat_start <= beat_starts[-1]:
            raise ValueError("The selected Short's beat timestamps must increase. Rebuild it in Gemini Handoff.")
        if not beat_starts and beat_start != 0:
            raise ValueError("The selected Short's first beat must start at [0:00]. Rebuild it in Gemini Handoff.")
        beat_starts.append(beat_start)
        beat_offsets.append(char_offset)
        cue_end = 0
        for shot in shots:
            if not isinstance(shot, dict):
                raise ValueError("The selected Short contains an invalid panel cue. Rebuild it in Gemini Handoff.")
            chapter, panel_id, cue = shot.get("chapter"), shot.get("panel_id"), shot.get("cue")
            if not all(isinstance(value, str) and value.strip() for value in (chapter, panel_id, cue)):
                raise ValueError("A panel cue is incomplete. Rebuild the Short in Gemini Handoff.")
            key = (chapter, panel_id)
            position = line.find(cue)
            if key in seen:
                raise ValueError(f"Panel {chapter} / {panel_id} is repeated in this Short.")
            if position < cue_end or line.find(cue, position + 1) >= 0:
                raise ValueError(f'The cue text “{cue}” does not appear exactly once in its narration beat.')
            cue_end = position + len(cue)
            seen.add(key)
            refs.append((key, char_offset + position, len(line)))
        script_parts.append(line)
        char_offset += len(line) + 1
    script = " ".join(script_parts)
    if not 5 <= len(refs) <= 24:
        raise ValueError(f"This Short needs 5–24 panel cues; found {len(refs)}. Rebuild it in Gemini Handoff.")
    # Align cue text to Whisper's word-level timings from the actual Enzo WAV.
    # Gemini beat timestamps are retained as a fallback if Whisper is absent.
    frames = []
    alignment = _align_words(script, _whisper_words(audio_path) or [])
    sync_method = "whisper_tiny_word_timestamps" if alignment else "beat_timestamp_estimate"
    if alignment:
        character_offsets, times = alignment
        for key, char_position, _ in refs:
            cursor = next((index for index, offset in enumerate(character_offsets)
                           if offset >= char_position), len(character_offsets) - 1)
            cue_seconds = max(0.0, times[cursor] / PLAYBACK_SPEED - PANEL_CUE_LEAD_SECONDS)
            frame = round(cue_seconds * FPS)
            frame = max(frame, frames[-1][1] + 1 if frames else 0)
            frames.append((key, frame))
    else:
        words = max(1, len(re.findall(r"\S+", script)))
        estimated_output_duration = words / 3.25 / PLAYBACK_SPEED
        timestamp_duration = max(estimated_output_duration, beat_starts[-1] + 1)
        duration_scale = duration / timestamp_duration
        for key, char_position, line_length in refs:
            beat_index = next((index for index, start_offset in enumerate(beat_offsets)
                               if start_offset <= char_position < start_offset + len(script_parts[index])),
                              len(script_parts) - 1)
            line_start = beat_offsets[beat_index]
            line_length = max(1, len(script_parts[beat_index]))
            start = beat_starts[beat_index]
            end = beat_starts[beat_index + 1] if beat_index + 1 < len(beat_starts) else timestamp_duration
            beat_fraction = (char_position - line_start) / line_length
            cue_seconds = max(0.0, (start + beat_fraction * (end - start)) * duration_scale - PANEL_CUE_LEAD_SECONDS)
            frame = round(cue_seconds * FPS)
            frame = max(frame, frames[-1][1] + 1 if frames else 0)
            frames.append((key, frame))
    if frames:
        frames[0] = (frames[0][0], 0)
    return script, frames, sync_method


def _full_bleed_frame(panel, scale):
    """Crop to portrait and fill every output pixel with panel artwork."""
    width, height = SIZE
    scaled_width, scaled_height = round(width * scale), round(height * scale)
    with panel.resize((scaled_width, scaled_height), Image.Resampling.LANCZOS) as scaled:
        left = (scaled_width - width) // 2
        top = (scaled_height - height) // 2
        return scaled.crop((left, top, left + width, top + height))


@lru_cache(maxsize=1)
def _watermark_layer():
    layer = Image.new("RGBA", (900, 100), (0, 0, 0, 0))
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 54)
    except OSError:
        font = ImageFont.load_default(size=54)
    ImageDraw.Draw(layer).text(
        (450, 50), "Unlimited Manhwa", font=font, anchor="mm",
        fill=(255, 255, 255, 175), stroke_width=3, stroke_fill=(0, 0, 0, 180),
    )
    return layer


def _add_watermark(frame):
    with frame.convert("RGBA") as output:
        output.alpha_composite(_watermark_layer(), (90, round(SIZE[1] * 0.7 - 50)))
        return output.convert("RGB")


def _render(downloads, metadata, audio_path, series, title, beats):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise ValueError("Install FFmpeg to create a Short video.")
    try:
        with wave.open(str(audio_path), "rb") as wav:
            duration = wav.getnframes() / wav.getframerate()
    except (wave.Error, EOFError, OSError):
        raise ValueError("The selected Enzo WAV is not readable.") from None
    if duration < 1:
        raise ValueError("The selected Enzo WAV is too short to make a video.")
    output_duration = duration / PLAYBACK_SPEED
    script, frames, sync_method = _timeline(beats, output_duration, audio_path)
    if frames[-1][1] / FPS >= output_duration:
        # Keep each cue visible for at least one frame while avoiding timestamps
        # beyond the audio. A short final phrase can otherwise round past EOF.
        spacing = max(1, round(output_duration * FPS / len(frames)))
        frames = [(panel, min(round(output_duration * FPS) - 1, index * spacing))
                  for index, (panel, _) in enumerate(frames)]
    panel_sources = {}
    for (chapter, panel_id), _ in frames:
        folder = chapter_folder(downloads, series, chapter)
        if not latest_strip(folder):
            raise ValueError(f"{chapter}: stitch this chapter and save its panels before making a video.")
        panel_sources[(chapter, panel_id)] = folder

    VIDEO_ROOT.mkdir(parents=True, exist_ok=True)
    identifier = uuid4().hex
    target = VIDEO_ROOT / f"{identifier}.mp4"
    with ExitStack() as stack:
        opened = {}

        def get_panel(key):
            chapter, panel_id = key
            if chapter not in opened:
                folder = panel_sources[key]
                strip, source = stack.enter_context(open_strip(folder, exact=True))
                boxes = read_review(folder, source)
                if boxes is None:
                    raise ValueError(f"{chapter}: save the panel review first.")
                opened[chapter] = (strip, boxes)
            strip, boxes = opened[chapter]
            match = re.fullmatch(r"P(\d+)", panel_id, re.IGNORECASE)
            if not match or int(match.group(1)) > len(boxes):
                raise ValueError(f"{chapter}: panel {panel_id} is not in its saved panel review.")
            left, top, right, bottom = boxes[int(match.group(1)) - 1]
            return strip.image(top, bottom, left, right)

        total_frames = max(round(output_duration * FPS), frames[-1][1] + 1)
        try:
            with subprocess.Popen([
                "ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pixel_format", "rgb24",
                "-video_size", f"{SIZE[0]}x{SIZE[1]}", "-framerate", str(FPS), "-i", "pipe:0",
                "-i", str(audio_path), "-map", "0:v:0", "-map", "1:a:0",
                "-af", f"atempo={PLAYBACK_SPEED}", "-t", str(output_duration),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-movflags", "+faststart", str(target),
            ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as encoder:
                for index, (key, frame) in enumerate(frames):
                    next_frame = frames[index + 1][1] if index + 1 < len(frames) else total_frames
                    count = max(1, next_frame - frame)
                    with get_panel(key) as crop:
                        with ImageOps.fit(crop, SIZE, method=Image.Resampling.LANCZOS) as fitted:
                            for step in range(count):
                                # Keep a fast, constant push-in for the entire panel hold.
                                # No reversal, snap, or pause is introduced mid-panel.
                                scale = MOTION_START_SCALE + (step / FPS) * MOTION_SCALE_PER_SECOND
                                with _full_bleed_frame(fitted, scale) as canvas:
                                    with _add_watermark(canvas) as watermarked:
                                        encoder.stdin.write(watermarked.tobytes())
                encoder.stdin.close()
                if encoder.wait():
                    error = encoder.stderr.read().decode("utf-8", errors="replace")[:1600]
                    raise RuntimeError(error or "FFmpeg could not encode this Short video.")
        except BaseException:
            target.unlink(missing_ok=True)
            raise
    metadata_out = {"id": identifier, "audio_id": metadata["id"], "series": series,
                    "title": title, "filename": target.name, "duration_seconds": round(output_duration, 2),
                    "source_duration_seconds": round(duration, 2), "playback_speed": PLAYBACK_SPEED,
                    "sync_method": sync_method,
                    "motion_method": "fast_constant_zoom_in_per_panel_hold",
                    "width": SIZE[0], "height": SIZE[1],
                    "panels": len({panel for panel, _ in frames})}
    (VIDEO_ROOT / f"{identifier}.json").write_text(json.dumps(metadata_out, ensure_ascii=False, indent=2))
    return metadata_out


def install(app: FastAPI, downloads: Path):
    @router.get("/files")
    def files(request: Request):
        local_request(request)
        if not VIDEO_ROOT.exists():
            return []
        result = []
        for path in VIDEO_ROOT.glob("*.json"):
            try:
                item = json.loads(path.read_text(encoding="utf-8"))
                video = VIDEO_ROOT / item.get("filename", "")
                if video.parent == VIDEO_ROOT and video.is_file() and not video.is_symlink():
                    result.append(item)
            except (OSError, ValueError, TypeError):
                continue
        return sorted(result, key=lambda item: item.get("id", ""), reverse=True)

    @router.post("/render")
    @workflow_activity.track("short-video", "Creating Short video")
    def render(body: RenderRequest, request: Request):
        local_request(request)
        if not _render_lock.acquire(blocking=False):
            raise HTTPException(409, "A Short video is already being rendered.")
        try:
            metadata, audio_path = _audio(body.audio_id)
            if metadata.get("series") != body.series or metadata.get("title") != body.title:
                raise ValueError("Choose the Enzo WAV generated for this exact Short.")
            return _render(downloads, metadata, audio_path, body.series, body.title, body.beats)
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            logging.exception("Short video rendering failed")
            raise HTTPException(502, "Could not render this Short video. Check the saved panels and FFmpeg, then retry.") from exc
        finally:
            _render_lock.release()

    @router.get("/file/{identifier}")
    def video(identifier: str, request: Request, download: bool = False):
        local_request(request)
        if not re.fullmatch(r"[a-f0-9]{32}", identifier):
            raise HTTPException(404, "Short video not found.")
        try:
            metadata = json.loads((VIDEO_ROOT / f"{identifier}.json").read_text(encoding="utf-8"))
            path = VIDEO_ROOT / metadata["filename"]
        except (OSError, ValueError, KeyError, TypeError):
            raise HTTPException(404, "Short video not found.") from None
        if path.parent != VIDEO_ROOT or not path.is_file() or path.is_symlink():
            raise HTTPException(404, "Short video not found.")
        return FileResponse(path, media_type="video/mp4", filename=path.name if download else None)

    app.include_router(router)
