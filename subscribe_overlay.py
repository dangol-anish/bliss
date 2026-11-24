"""Composite the channel subscribe animation over rendered videos."""
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
ASSET = ROOT / "assets" / "youtube-modern-subscribe-1920x1080.mp4"
ANIMATION_SECONDS = 4.075
LANDSCAPE_START_SECONDS = 7.0
SHORT_START_SECONDS = 4.0


class OverlayCancelled(Exception):
    """Raised when a preview is cancelled during the branding pass."""


def apply_subscribe_overlay(video: Path, *, start_seconds: float, size: tuple[int, int],
                            vertical: bool = False, cancel_event=None) -> None:
    """Atomically key and composite the supplied animation over an MP4."""
    if not ASSET.is_file():
        raise ValueError(f"The subscribe animation is missing: {ASSET}")
    if not video.is_file():
        raise ValueError("The rendered video is missing before the subscribe animation pass.")

    width, height = size
    crop = ""
    if vertical:
        # The visible animation occupies the bottom center of its green canvas.
        crop = "crop=768:336:600:744,"
        overlay_width = -2
        overlay_height = round(height * 0.14)
        overlay_x = f"({width}-overlay_w)/2"
        overlay_y = f"{round(height * 0.625)}-overlay_h/2"
    else:
        overlay_width, overlay_height = width, height
        overlay_x = "0"
        overlay_y = "0"

    start = max(0.0, float(start_seconds))
    video_filter = (
        f"[1:v]trim=duration={ANIMATION_SECONDS},setpts=PTS-STARTPTS+{start}/TB,"
        f"chromakey=0x01b140:0.06:0.02,format=rgba,"
        f"{crop}scale={overlay_width}:{overlay_height}:flags=lanczos[brand];"
        f"[0:v][brand]overlay=x={overlay_x}:y={overlay_y}:eof_action=pass[v]"
    )
    audio_filter = (
        f"[1:a]atrim=duration={ANIMATION_SECONDS},asetpts=PTS-STARTPTS+{start}/TB,"
        "volume=0.6[brand_audio];"
        "[0:a][brand_audio]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]"
    )
    with TemporaryDirectory(prefix="bliss-brand-", dir=video.parent) as temporary:
        output = Path(temporary) / "branded.mp4"
        encoder = subprocess.Popen([
            "ffmpeg", "-v", "error", "-nostdin", "-y",
            "-i", str(video), "-i", str(ASSET),
            "-filter_complex", f"{video_filter};{audio_filter}",
            "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(output),
        ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        while encoder.poll() is None:
            if cancel_event is not None and cancel_event.wait(0.2):
                encoder.kill()
                encoder.wait()
                raise OverlayCancelled("Video branding was cancelled.")
            try:
                encoder.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                pass
        if encoder.returncode:
            error = encoder.stderr.read()[:2000]
            raise RuntimeError(error or "FFmpeg could not add the subscribe animation.")
        if cancel_event is not None and cancel_event.is_set():
            raise OverlayCancelled("Video branding was cancelled.")
        output.replace(video)
