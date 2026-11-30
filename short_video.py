"""Render a vertical Short video from a saved Enzo WAV and Gemini panel cues."""
import json
import logging
import math
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import wave
from contextlib import ExitStack, contextmanager
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from app_assets import SHORTS_BACKGROUND_MUSIC
from panel_review import latest_strip, open_strip, read_review
from recap_preview import FPS, registered_process, run_child
from renumber import chapter_folder
from studio_bridge import local_request
from video_downloads import export_video
from subscribe_overlay import (
    ANIMATION_SECONDS,
    SHORT_START_SECONDS,
    apply_subscribe_overlay,
)
import workflow_activity

SIZE = (1080, 1920)
PLAYBACK_SPEED = 1.1
# Let each panel appear just before its matching spoken cue.
PANEL_CUE_LEAD_SECONDS = 0.2
PANEL_FULL_FRAME_THRESHOLD = 0.82
PANEL_BACKGROUND_BLUR = 48
MAX_PANEL_FRAMES = int(1.5 * FPS)
PANEL_HOLD_TOLERANCE_FRAMES = int(0.5 * FPS)
ROOT = Path(__file__).resolve().parent
AUDIO_ROOT = ROOT / "data" / "enzo_audio"
VIDEO_ROOT = ROOT / "data" / "short_videos"
MUSIC_PATH = SHORTS_BACKGROUND_MUSIC
MUSIC_VOLUME = 0.1
MUSIC_PLAYBACK_SPEED = PLAYBACK_SPEED
CAPTION_WORDS_PER_GROUP = 1
CAPTION_GAP_SECONDS = 0.45
CAPTION_FONT_SIZE = 96
CAPTION_CENTER_HEIGHT = 0.50
SILENCE_FILTER = (
    "silenceremove=start_periods=1:start_duration=0.18:start_threshold=-48dB:start_silence=0.06:"
    "stop_periods=-1:stop_duration=0.16:stop_threshold=-48dB:stop_silence=0.06"
)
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
        candidate = Path.home() / "Library" / "Python" / f"{sys.version_info.major}.{sys.version_info.minor}" / "bin" / "whisper"
        if candidate.is_file():
            executable = str(candidate)
    if executable is None:
        return None

    try:
        with tempfile.TemporaryDirectory(prefix="bliss-whisper-") as temporary:
            run_child([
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


def _timeline(beats, duration, word_timings):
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
    if not 5 <= len(refs) <= 120:
        raise ValueError(f"This Short needs 5–120 panel cues; found {len(refs)}. Rebuild it in Gemini Handoff.")
    # Align cue text to Whisper's word-level timings from the actual Enzo WAV.
    # Gemini beat timestamps are retained as a fallback if Whisper is absent.
    frames = []
    alignment = _align_words(script, word_timings or [])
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
        max_frame = max(0, math.ceil(duration * FPS) - 1)
        if len(frames) > max_frame + 1:
            raise ValueError("The voiceover is too short for the number of panel cues in this Short.")
        positions = [max(0, min(frame, max_frame)) for _, frame in frames]
        for index in range(1, len(positions)):
            positions[index] = max(positions[index], positions[index - 1] + 1)
        if positions[-1] > max_frame:
            for index in range(len(positions) - 1, 0, -1):
                positions[index] = min(positions[index], max_frame - (len(positions) - 1 - index))
            positions[0] = 0
            for index in range(1, len(positions)):
                positions[index] = max(positions[index], positions[index - 1] + 1)
        frames = [(key, positions[index]) for index, (key, _) in enumerate(frames)]
    return script, frames, sync_method


def _full_bleed_frame(panel, scale):
    """Crop to portrait and fill every output pixel with panel artwork."""
    width, height = SIZE
    scaled_width, scaled_height = round(width * scale), round(height * scale)
    with panel.resize((scaled_width, scaled_height), Image.Resampling.LANCZOS) as scaled:
        left = (scaled_width - width) // 2
        top = (scaled_height - height) // 2
        return scaled.crop((left, top, left + width, top + height))


@contextmanager
def _panel_layers(panel):
    """Keep near-portrait panels full bleed; show smaller panels over a blurred fill."""
    width, height = SIZE
    with ExitStack() as stack:
        contained = stack.enter_context(ImageOps.contain(panel, SIZE, method=Image.Resampling.LANCZOS))
        fill_ratio = min(contained.width / width, contained.height / height)
        if fill_ratio >= PANEL_FULL_FRAME_THRESHOLD:
            fitted = stack.enter_context(ImageOps.fit(panel, SIZE, method=Image.Resampling.LANCZOS))
            yield fitted, None, 1.16
            return
        background = stack.enter_context(ImageOps.fit(panel, SIZE, method=Image.Resampling.LANCZOS))
        blurred = stack.enter_context(background.filter(ImageFilter.GaussianBlur(PANEL_BACKGROUND_BLUR)))
        dimmed = stack.enter_context(ImageEnhance.Brightness(blurred).enhance(0.62))
        yield contained, dimmed, 1.12


def _panel_frame(panel, blurred_background, scale, max_scale):
    if blurred_background is None:
        return _full_bleed_frame(panel, scale)
    # Scale the foreground within its fit bounds so all artwork stays visible.
    factor = scale / max_scale
    size = (max(1, round(panel.width * factor)), max(1, round(panel.height * factor)))
    with panel.resize(size, Image.Resampling.LANCZOS) as foreground:
        frame = blurred_background.copy()
        frame.paste(foreground, ((SIZE[0] - size[0]) // 2, (SIZE[1] - size[1]) // 2))
        return frame


def _normalize_panel_holds(cues, total_frames):
    """Correct small cue-timing overruns; preserve story timing across longer pauses."""
    for index in range(1, len(cues)):
        previous_frame = cues[index - 1][1]
        key, frame = cues[index]
        hold = frame - previous_frame
        if MAX_PANEL_FRAMES < hold <= MAX_PANEL_FRAMES + PANEL_HOLD_TOLERANCE_FRAMES:
            corrected = previous_frame + MAX_PANEL_FRAMES
            logging.info("Advanced panel cue %s / %s by %.2fs to fit the target hold.",
                         key[0], key[1], (frame - corrected) / FPS)
            cues[index] = (key, corrected)
        elif hold > MAX_PANEL_FRAMES:
            logging.warning("Panel cue %s / %s holds for %.2fs; preserving speech timing.",
                            cues[index - 1][0][0], cues[index - 1][0][1], hold / FPS)

    if cues and total_frames - cues[-1][1] > MAX_PANEL_FRAMES:
        logging.warning("The final panel holds for %.2fs to cover the end of the narration.",
                        (total_frames - cues[-1][1]) / FPS)


def _caption_font(size):
    candidates = (
        "/System/Library/Fonts/Supplemental/Arial Black.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    )
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


@lru_cache(maxsize=1)
def _watermark_layer():
    layer = Image.new("RGBA", (900, 100), (0, 0, 0, 0))
    font = _caption_font(54)
    ImageDraw.Draw(layer).text(
        (450, 50), "Unlimited Manhwa", font=font, anchor="mm",
        fill=(255, 255, 255, 175), stroke_width=3, stroke_fill=(0, 0, 0, 180),
    )
    return layer


@lru_cache(maxsize=1024)
def _caption_layer(text):
    width, height = 1040, 320
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    font_size = CAPTION_FONT_SIZE
    font = _caption_font(font_size)
    draw = ImageDraw.Draw(layer)
    words = text.upper().split()
    lines, current = [], ""
    max_line_width = width - 56
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and draw.textlength(candidate, font=font) > max_line_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    while max((draw.textlength(line, font=font) for line in lines), default=0) > max_line_width and font_size > 52:
        font_size -= 4
        font = _caption_font(font_size)

    boxes = [draw.textbbox((0, 0), line, font=font, stroke_width=11) for line in lines]
    line_heights = [box[3] - box[1] for box in boxes]
    line_gap = 4
    total_height = sum(line_heights) + line_gap * max(0, len(lines) - 1)
    y = (height - total_height) // 2
    for line, box, line_height in zip(lines, boxes, line_heights):
        line_width = draw.textlength(line, font=font)
        x = (width - line_width) / 2 - box[0]
        draw.text((x, y - box[1]), line, font=font, fill=(255, 248, 0, 255),
                  stroke_width=11, stroke_fill=(0, 0, 0, 255))
        y += line_height + line_gap
    return layer


def _caption_events(words, duration, script):
    spoken = []
    for word in words or []:
        value = word.get("word")
        start, end = word.get("start"), word.get("end")
        if not isinstance(value, str) or not value.strip() or not isinstance(start, (int, float)):
            continue
        value = "".join(char for char in value.strip() if not unicodedata.category(char).startswith("P"))
        if not value:
            continue
        if not isinstance(end, (int, float)):
            end = start + 0.18
        start = max(0.0, min(duration, float(start) / PLAYBACK_SPEED))
        end = max(start + 1 / FPS, min(duration, float(end) / PLAYBACK_SPEED))
        if start < duration:
            spoken.append({"text": value.strip(), "start": start, "end": end})
    method = "whisper_word_timing"
    if not spoken:
        tokens = re.findall(r"\S+", script)
        if not tokens:
            raise ValueError("The narration is empty, so captions cannot be created.")
        weights = [1.5 if re.search(r"[.!?]$", token) else 1.0 for token in tokens]
        total_weight = sum(weights)
        elapsed = 0.0
        source_duration = duration * PLAYBACK_SPEED
        for token, weight in zip(tokens, weights):
            start = elapsed / total_weight * source_duration
            elapsed += weight
            end = elapsed / total_weight * source_duration
            spoken.append({"text": "".join(
                char for char in token if not unicodedata.category(char).startswith("P")
            ), "start": start / PLAYBACK_SPEED, "end": end / PLAYBACK_SPEED})
        spoken = [word for word in spoken if word["text"]]
        method = "estimated_word_timing"
        logging.warning("Whisper word timings are unavailable; using estimated caption timing.")

    groups, group = [], []
    for word in spoken:
        punctuation = bool(re.search(r"[.!?]$", word["text"]))
        paused = bool(group and word["start"] - group[-1]["end"] > CAPTION_GAP_SECONDS)
        if group and (len(group) >= CAPTION_WORDS_PER_GROUP or paused):
            groups.append(group)
            group = []
        group.append(word)
        if punctuation:
            groups.append(group)
            group = []
    if group:
        groups.append(group)

    events = []
    for group in groups:
        prefix = []
        for word in group:
            prefix.append(word["text"])
            frame = max(0, round(word["start"] * FPS))
            events.append((frame, _caption_layer(" ".join(prefix))))
        clear_frame = max(events[-1][0], round(group[-1]["end"] * FPS))
        events.append((clear_frame, None))
    return sorted(events, key=lambda item: (item[0], item[1] is not None)), method


def _add_watermark(frame, caption=None):
    with frame.convert("RGBA") as output:
        output.alpha_composite(_watermark_layer(), (90, round(SIZE[1] * 0.7 - 50)))
        if caption is not None:
            caption_top = round(SIZE[1] * CAPTION_CENTER_HEIGHT - caption.height / 2)
            output.alpha_composite(caption, ((SIZE[0] - caption.width) // 2, caption_top))
        return output.convert("RGB")


def _render(downloads, metadata, audio_path, series, title, beats, lock):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise ValueError("Install FFmpeg to create a Short video.")
    if not MUSIC_PATH.is_file() or MUSIC_PATH.is_symlink():
        raise ValueError("Restore assets/audio/shorts-bg-music.MP3 to render a Short.")
    try:
        with wave.open(str(audio_path), "rb") as wav:
            duration = wav.getnframes() / wav.getframerate()
    except (wave.Error, EOFError, OSError):
        raise ValueError("The selected Enzo WAV is not readable.") from None
    if duration < 1:
        raise ValueError("The selected Enzo WAV is too short to make a video.")

    with tempfile.TemporaryDirectory(prefix="bliss-short-audio-") as temporary:
        trimmed_audio = Path(temporary) / "narration-trimmed.wav"
        try:
            run_child([
                "ffmpeg", "-v", "error", "-y", "-i", str(audio_path),
                "-af", SILENCE_FILTER, "-c:a", "pcm_s16le", str(trimmed_audio),
            ], check=True, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError):
            raise ValueError("Could not remove silent gaps from the Enzo voiceover.") from None
        try:
            with wave.open(str(trimmed_audio), "rb") as wav:
                trimmed_duration = wav.getnframes() / wav.getframerate()
        except (wave.Error, EOFError, OSError):
            raise ValueError("The silence-trimmed Enzo WAV is not readable.") from None
        if trimmed_duration < 1:
            raise ValueError("The Enzo voiceover is too short after removing silence.")
        return _render_trimmed(
            downloads, metadata, trimmed_audio, duration, trimmed_duration,
            series, title, beats, lock,
        )


def _render_trimmed(downloads, metadata, audio_path, source_duration, duration, series, title, beats, lock):
    output_duration = duration / PLAYBACK_SPEED
    music_source_duration = output_duration * MUSIC_PLAYBACK_SPEED
    word_timings = _whisper_words(audio_path)
    script, frames, sync_method = _timeline(beats, output_duration, word_timings)
    caption_events, caption_sync_method = _caption_events(word_timings, output_duration, script)
    panel_sources = {}
    for (chapter, panel_id), _ in frames:
        folder = chapter_folder(downloads, series, chapter)
        if not latest_strip(folder):
            raise ValueError(f"{chapter}: stitch this chapter and save its panels before making a video.")
        panel_sources[chapter] = folder

    VIDEO_ROOT.mkdir(parents=True, exist_ok=True)
    identifier = uuid4().hex
    target = VIDEO_ROOT / f"{identifier}.mp4"
    with ExitStack() as stack:
        chapter_locks = lock.acquire_read(
            "creating a Short", [(folder.parent, folder.name) for folder in panel_sources.values()]
        )
        stack.callback(lock.release_read, chapter_locks)
        opened = {}

        def chapter_panels(chapter):
            if chapter not in opened:
                folder = panel_sources[chapter]
                strip, source = stack.enter_context(open_strip(folder, exact=True))
                boxes = read_review(folder, source)
                if boxes is None:
                    raise ValueError(f"{chapter}: save the panel review first.")
                opened[chapter] = (strip, boxes)
            return opened[chapter]

        def get_panel(key):
            chapter, panel_id = key
            strip, boxes = chapter_panels(chapter)
            match = re.fullmatch(r"P(\d+)", panel_id, re.IGNORECASE)
            if not match or int(match.group(1)) > len(boxes):
                raise ValueError(f"{chapter}: panel {panel_id} is not in its saved panel review.")
            left, top, right, bottom = boxes[int(match.group(1)) - 1]
            return strip.image(top, bottom, left, right)

        # Resolve all panel references before encoding. A missing late cue
        # should not waste a full render or leave a partial MP4 behind.
        for (chapter, panel_id), _ in frames:
            _, boxes = chapter_panels(chapter)
            match = re.fullmatch(r"P(\d+)", panel_id, re.IGNORECASE)
            if not match or int(match.group(1)) > len(boxes):
                raise ValueError(f"{chapter}: panel {panel_id} is not in its saved panel review.")

        total_frames = max(round(output_duration * FPS), frames[-1][1] + 1)
        _normalize_panel_holds(frames, total_frames)
        caption_event_index = 0
        active_caption = None
        video_frame = 0
        try:
            with registered_process(subprocess.Popen([
                "ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pixel_format", "rgb24",
                "-video_size", f"{SIZE[0]}x{SIZE[1]}", "-framerate", str(FPS), "-i", "pipe:0",
                "-i", str(audio_path), "-stream_loop", "-1", "-i", str(MUSIC_PATH),
                "-map", "0:v:0", "-map", "[a]",
                "-filter_complex",
                f"[1:a]atempo={PLAYBACK_SPEED},atrim=duration={output_duration},asetpts=PTS-STARTPTS,"
                "asplit=2[voice_for_duck][voice_mix];"
                f"[2:a]atrim=start=0:duration={music_source_duration},atempo={MUSIC_PLAYBACK_SPEED},"
                f"atrim=duration={output_duration},asetpts=PTS-STARTPTS,volume={MUSIC_VOLUME},"
                f"afade=t=in:st=0:d=0.5,afade=t=out:st={max(0.0, output_duration - 0.7)}:d=0.7[music];"
                "[music][voice_for_duck]sidechaincompress=threshold=0.08:ratio=4:attack=20:release=350:makeup=1[ducked];"
                "[voice_mix][ducked]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]",
                "-t", str(output_duration),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-movflags", "+faststart", str(target),
            ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)) as encoder, encoder:
                for index, (key, frame) in enumerate(frames):
                    next_frame = frames[index + 1][1] if index + 1 < len(frames) else total_frames
                    count = max(1, next_frame - frame)
                    with get_panel(key) as crop:
                        with _panel_layers(crop) as (panel_layer, blurred_background, max_scale):
                            for step in range(count):
                                while (caption_event_index < len(caption_events)
                                       and caption_events[caption_event_index][0] <= video_frame):
                                    active_caption = caption_events[caption_event_index][1]
                                    caption_event_index += 1
                                progress = step / max(1, count - 1)
                                scale = 1 + (max_scale - 1) * progress
                                with _panel_frame(panel_layer, blurred_background, scale, max_scale) as canvas:
                                    with _add_watermark(canvas, active_caption) as watermarked:
                                        try:
                                            encoder.stdin.write(watermarked.tobytes())
                                        except BrokenPipeError:
                                            error = encoder.stderr.read().decode("utf-8", errors="replace")[:1600]
                                            code = encoder.wait()
                                            raise RuntimeError(
                                                f"FFmpeg exited with status {code}: {error or 'no error details'}"
                                            ) from None
                                video_frame += 1
                encoder.stdin.close()
                if encoder.wait():
                    error = encoder.stderr.read().decode("utf-8", errors="replace")[:1600]
                    raise RuntimeError(error or "FFmpeg could not encode this Short video.")
        except BaseException:
            target.unlink(missing_ok=True)
            raise
    subscribe_start = min(SHORT_START_SECONDS, max(0.0, output_duration - ANIMATION_SECONDS))
    try:
        apply_subscribe_overlay(
            target, start_seconds=subscribe_start, size=SIZE, vertical=True,
        )
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    metadata_out = {"id": identifier, "audio_id": metadata["id"], "series": series,
                    "title": title, "filename": target.name, "duration_seconds": round(output_duration, 2),
                    "source_duration_seconds": round(source_duration, 2),
                    "narration_duration_after_silence_trim_seconds": round(duration, 2),
                    "silence_removed_seconds": round(source_duration - duration, 2),
                    "playback_speed": PLAYBACK_SPEED,
                    "background_music": MUSIC_PATH.name, "background_music_volume": MUSIC_VOLUME,
                    "background_music_speed": MUSIC_PLAYBACK_SPEED,
                    "background_music_source_seconds": round(music_source_duration, 2),
                    "captions": "single_word_no_punctuation_yellow_bold_96px_black_stroke_50_percent_height",
                    "caption_sync_method": caption_sync_method,
                    "sync_method": sync_method,
                    "motion_method": "continuous_centered_zoom_with_spoken_cue_timing",
                    "subscribe_animation_start_seconds": round(subscribe_start, 2),
                    "subscribe_animation_duration_seconds": ANIMATION_SECONDS,
                    "width": SIZE[0], "height": SIZE[1],
                    "panels": len(frames),
                    "max_panel_seconds": max(end - start for start, end in zip(
                        [frame for _, frame in frames],
                        [frame for _, frame in frames[1:]] + [total_frames],
                    )) / FPS}
    (VIDEO_ROOT / f"{identifier}.json").write_text(json.dumps(metadata_out, ensure_ascii=False, indent=2))
    return metadata_out


def install(app: FastAPI, downloads: Path, *, lock):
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
            return _render(downloads, metadata, audio_path, body.series, body.title, body.beats, lock)
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            logging.exception("Short video rendering failed")
            raise HTTPException(502, "Could not render this Short video. Check the saved panels and FFmpeg, then retry.") from exc
        finally:
            _render_lock.release()

    @router.delete("/file/{identifier}")
    @router.post("/file/{identifier}")
    @router.get("/file/{identifier}")
    def video(identifier: str, request: Request, download: bool = False):
        local_request(request)
        if not re.fullmatch(r"[a-f0-9]{32}", identifier):
            raise HTTPException(404, "Short video not found.")
        try:
            record = VIDEO_ROOT / f"{identifier}.json"
            if record.is_symlink():
                raise ValueError("Invalid Short video record")
            metadata = json.loads(record.read_text(encoding="utf-8"))
            path = VIDEO_ROOT / metadata["filename"]
        except (OSError, ValueError, KeyError, TypeError):
            raise HTTPException(404, "Short video not found.") from None
        if path.parent != VIDEO_ROOT or not path.is_file() or path.is_symlink():
            raise HTTPException(404, "Short video not found.")
        if request.method == "DELETE":
            if path.suffix.lower() != ".mp4" or path == record:
                raise HTTPException(404, "Short video not found.")
            try:
                path.unlink()
                record.unlink(missing_ok=True)
            except OSError as exc:
                raise HTTPException(409, "Could not delete the saved Short video.") from exc
            return {"deleted": True}
        filename = f"{metadata.get('series') or 'Short'} - {metadata.get('title') or identifier}.mp4"
        if request.method == "POST":
            return export_video(path, filename)
        return FileResponse(path, media_type="video/mp4", filename=filename if download else None)

    app.include_router(router)
