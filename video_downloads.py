"""Local destination for explicit video exports."""
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from fastapi import APIRouter, HTTPException, Request

from desktop import choose_video_folder
from studio_bridge import local_request

router = APIRouter(prefix="/api/video-downloads")
preference = Path(__file__).resolve().parent / "data" / "video-download-folder.txt"
picker_lock = Lock()


def selected_folder():
    try:
        return preference.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


@router.get("/folder")
def get_folder(request: Request):
    local_request(request)
    return {"folder": selected_folder()}


@router.post("/folder")
def pick_folder(request: Request):
    local_request(request)
    if not picker_lock.acquire(blocking=False):
        raise HTTPException(409, "The folder picker is already open.")
    try:
        folder = choose_video_folder()
        if folder:
            preference.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=preference.parent, delete=False) as temporary:
                temporary.write(folder.encode("utf-8"))
            try:
                os.replace(temporary.name, preference)
            finally:
                Path(temporary.name).unlink(missing_ok=True)
        return {"folder": selected_folder()}
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(500, "Bliss could not choose the video download folder.") from exc
    finally:
        picker_lock.release()


def export_video(source, filename):
    folder = selected_folder()
    if not folder:
        return {"name": None}

    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", filename[:-4]).strip(" .") or "Video"
    if re.match(r"^(CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³]) *(\.|$)", stem, re.I):
        stem = "_" + stem
    stem = stem.encode("utf-8")[:220].decode("utf-8", errors="ignore").rstrip(" .")
    try:
        with source.open("rb") as original:
            for number in range(1, 10000):
                suffix = "" if number == 1 else f" ({number})"
                target = Path(folder) / f"{stem}{suffix}.mp4"
                try:
                    output = target.open("xb")
                except (FileExistsError, IsADirectoryError):
                    continue
                try:
                    with output:
                        shutil.copyfileobj(original, output)
                except OSError:
                    target.unlink(missing_ok=True)
                    raise
                return {"name": target.name}
    except OSError as exc:
        raise HTTPException(409, "Could not save to the selected folder. Choose a writable folder and retry.") from exc
    raise HTTPException(409, "Too many files share this video name in the selected folder.")
