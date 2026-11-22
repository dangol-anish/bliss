"""Download one YouTube video for local work."""

import argparse
from pathlib import Path
from urllib.parse import urlsplit

import yt_dlp


YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Download YouTube videos as MP4s.")
    parser.add_argument("url", help="YouTube video or channel URL")
    parser.add_argument("--top", type=int,
                        help="download the N most-viewed videos from a channel")
    parser.add_argument("--output-dir", type=Path, default=Path("data/youtube"),
                        help="folder for the downloaded video (default: data/youtube)")
    args = parser.parse_args()

    parts = urlsplit(args.url)
    if parts.scheme not in {"http", "https"} or parts.hostname not in YOUTUBE_HOSTS:
        parser.error("provide a YouTube video URL")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    options = {
        "format": "bestvideo*+bestaudio/best",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "outtmpl": str(args.output_dir / "%(title)s [%(id)s].%(ext)s"),
    }
    try:
        with yt_dlp.YoutubeDL(options) as downloader:
            if args.top is None:
                downloader.download([args.url])
            else:
                if args.top < 1:
                    parser.error("--top must be a positive number")
                info = downloader.extract_info(args.url, download=False)
                entries = info.get("entries") or []
                videos = {}
                for entry in entries:
                    if entry and entry.get("id") and entry.get("view_count") is not None:
                        videos[entry["id"]] = entry
                selected = sorted(videos.values(),
                                  key=lambda video: video["view_count"], reverse=True)[:args.top]
                if not selected:
                    parser.error("could not read view counts from this channel")
                print(f"Downloading {len(selected)} most-viewed videos:")
                for video in selected:
                    print(f"{video['view_count']:,} views  {video.get('title', video['id'])}")
                for video in selected:
                    downloader.download([video.get("webpage_url") or
                                         f"https://www.youtube.com/watch?v={video['id']}"])
    except yt_dlp.utils.DownloadError as exc:
        parser.exit(1, f"Download failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
