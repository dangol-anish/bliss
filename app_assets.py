"""Canonical locations for files shipped alongside Bliss."""

from pathlib import Path


APP_ROOT = Path(__file__).resolve().parent
ASSETS_ROOT = APP_ROOT / "assets"
MODEL_ASSETS = ASSETS_ROOT / "models"
AUDIO_ASSETS = ASSETS_ROOT / "audio"
EPISODE_ONE_BELL = AUDIO_ASSETS / "episode-one-bell.mp3"
SHORTS_BACKGROUND_MUSIC = AUDIO_ASSETS / "shorts-bg-music.MP3"
BLISS_LOGO = ASSETS_ROOT / "bliss-logo.png"
SUBSCRIBE_ANIMATION = ASSETS_ROOT / "youtube-modern-subscribe-1920x1080.mp4"
WATERMARK_FONT = MODEL_ASSETS / "bounding_box" / "Ubuntu-B.ttf"
