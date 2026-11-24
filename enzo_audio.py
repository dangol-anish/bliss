"""Independent Google AI Studio Enzo speech generation bridge."""
import base64
import json
import re
import secrets
import threading
import time
import wave
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

router = APIRouter(prefix="/api/enzo-audio")
_lock = threading.RLock()
_generate_lock = threading.Lock()
_pair_code = None
_pair_deadline = 0
_connection = None
_pending = None
_cancel_requested = threading.Event()
_cancel_command_id = None
_active = {"running": False, "message": ""}
_progress_labels = {
    "opening_speech_playground": "Opening the AI Studio speech page…",
    "preparing_speech": "Preparing the Enzo speech settings…",
    "selecting_voice": "Selecting the Enzo voice…",
    "entering_narration": "Adding the narration to AI Studio…",
    "ready_to_submit": "Speech is ready; sending the narration to AI Studio…",
    "submitting_audio": "Sending the narration to AI Studio…",
    "waiting_for_audio": "AI Studio is generating the voiceover…",
    "retrieving_audio": "Retrieving the generated WAV…",
}
_root = Path(__file__).resolve().parent / "data" / "enzo_audio"
_download_dirs = tuple(dict.fromkeys((
    Path.home() / "Documents" / "audio",
    Path.home() / "Downloads",
)))
_extension = re.compile(r"^[a-p]{32}$")


def _local(request: Request):
    if request.headers.get("host") not in {"127.0.0.1:8000", "localhost:8000", "testserver"}:
        raise HTTPException(403, "Open Bliss at http://127.0.0.1:8000.")
    origin = request.headers.get("origin")
    if origin and origin not in {"http://127.0.0.1:8000", "http://localhost:8000"}:
        raise HTTPException(403, "Use the Enzo Audio page in Bliss.")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Use the Enzo Audio page in Bliss.")


def _extension_request(request: Request):
    ident = request.headers.get("x-enzo-audio-extension", "")
    origin = request.headers.get("origin")
    if not _extension.fullmatch(ident) or origin not in (None, "chrome-extension://" + ident):
        raise HTTPException(403, "Only the paired Enzo Audio extension can connect.")
    if request.headers.get("host") not in {"127.0.0.1:8000", "testserver"}:
        raise HTTPException(403, "Use the loopback app address.")
    return ident


def _authenticate(request: Request):
    ident = _extension_request(request)
    supplied = request.headers.get("authorization", "")
    with _lock:
        if (not _connection or _connection["id"] != ident or
                not secrets.compare_digest(supplied, "Bearer " + _connection["token"])):
            raise HTTPException(403, "Pair the extension from Enzo Audio in Bliss.")
        _connection["seen"] = time.monotonic()


@router.get("/status")
def status(request: Request):
    _local(request)
    with _lock:
        return {"paired": bool(_connection),
                "connected": bool(_connection and time.monotonic() - _connection["seen"] < 15),
                **_active}


@router.post("/code")
def code(request: Request):
    global _pair_code, _pair_deadline
    _local(request)
    with _lock:
        _pair_code = secrets.token_urlsafe(24)
        _pair_deadline = time.monotonic() + 300
        return {"code": _pair_code, "expires_seconds": 300}


class Pair(BaseModel):
    code: str = Field(min_length=1, max_length=100)


@router.post("/pair")
def pair(body: Pair, request: Request):
    global _connection, _pair_code
    ident = _extension_request(request)
    with _lock:
        if not _pair_code or time.monotonic() > _pair_deadline or not secrets.compare_digest(body.code, _pair_code):
            raise HTTPException(403, "Generate a fresh pairing code from Enzo Audio in Bliss.")
        _connection = {"id": ident, "token": secrets.token_urlsafe(32), "seen": time.monotonic()}
        _pair_code = None
        return {"token": _connection["token"]}


@router.post("/disconnect")
def disconnect(request: Request):
    global _connection, _pair_code
    _local(request)
    with _lock:
        if _active["running"]:
            raise HTTPException(409, "Wait for Enzo audio generation to finish before disconnecting.")
        _connection = None
        _pair_code = None
    return {"disconnected": True}


@router.post("/cancel")
def cancel(request: Request):
    global _cancel_command_id
    _local(request)
    with _lock:
        if not _active["running"]:
            return {"cancelled": False}
        _cancel_requested.set()
        if _pending:
            _pending["cancel"].set()
            _cancel_command_id = _pending["id"]
            _pending["cancel_deadline"] = time.monotonic() + 10
        _active["message"] = "Stopping Enzo audio…"
    return {"cancelled": True}


class Progress(BaseModel):
    id: str = Field(pattern="^[a-f0-9]{32}$")
    step: str = Field(max_length=80)


@router.post("/progress")
def progress(body: Progress, request: Request):
    _authenticate(request)
    with _lock:
        if not _pending or _pending["id"] != body.id or not _pending["claimed"] or "result" in _pending:
            raise HTTPException(409, "This Enzo Audio action is no longer active.")
        _pending["progress"] = body.step
        _active["message"] = _progress_labels.get(body.step, "Working in Google AI Studio…")
    return {"saved": True}


@router.post("/heartbeat")
def heartbeat(request: Request):
    _authenticate(request)
    with _lock:
        return {"alive": True,
                "cancelled": _cancel_command_id is not None,
                "command_id": _cancel_command_id}


@router.post("/poll")
def poll(request: Request):
    _authenticate(request)
    with _lock:
        if (not _pending or _pending["claimed"] or _pending["cancel"].is_set() or
                time.time() * 1000 > _pending["expiresAt"]):
            return {"command": None}
        _pending["claimed"] = True
        return {"command": {key: _pending[key] for key in ("id", "action", "payload", "expiresAt")}}


class Result(BaseModel):
    id: str = Field(pattern="^[a-f0-9]{32}$")
    value: dict = Field(default_factory=dict)


class Permit(BaseModel):
    id: str = Field(pattern="^[a-f0-9]{32}$")


@router.post("/permit")
def permit(body: Permit, request: Request):
    _authenticate(request)
    with _lock:
        if (not _pending or _pending["id"] != body.id or _pending["action"] != "submit" or
                not _pending["claimed"] or _pending.get("permitted") or _pending["cancel"].is_set()):
            raise HTTPException(409, "This Enzo audio submission was stopped or expired.")
        _pending["permitted"] = True
    return {"permitted": True}


@router.post("/result")
async def result(request: Request):
    global _cancel_command_id
    _authenticate(request)
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 40_000_000:
            raise HTTPException(413, "The generated audio response is too large.")
    try:
        body = Result.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(400, "The Enzo Audio browser response is malformed.") from None
    with _lock:
        if body.id == _cancel_command_id:
            _cancel_command_id = None
        if not _pending or _pending["id"] != body.id or not _pending["claimed"]:
            raise HTTPException(409, "This Enzo Audio browser command expired.")
        if "result" not in _pending:
            _pending["result"] = body.value
    return {"saved": True}


def _command(action, payload=None, *, timeout=35):
    global _pending
    with _lock:
        if not _connection or time.monotonic() - _connection["seen"] > 15:
            raise RuntimeError("Connect the Enzo Audio extension to a separate AI Studio speech tab, then retry.")
        if _pending is not None:
            raise RuntimeError("An earlier Enzo Audio browser action is unresolved. Inspect its tab before retrying.")
        entry = {"id": secrets.token_hex(16), "action": action, "payload": payload or {},
                 "claimed": False, "expiresAt": int((time.time() + timeout) * 1000),
                 "cancel": _cancel_requested}
        _pending = entry
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            with _lock:
                if "result" in entry:
                    value = entry["result"]
                    if value.get("error"):
                        raise RuntimeError(str(value["error"])[:1600])
                    return value
                if entry["cancel"].is_set():
                    cancel_deadline = entry.get("cancel_deadline", 0)
                    if not cancel_deadline or time.monotonic() >= cancel_deadline:
                        raise RuntimeError("Enzo audio generation was stopped.")
            time.sleep(0.1)
        raise RuntimeError("The Enzo Audio extension did not finish in time. Check its AI Studio tab before retrying.")
    finally:
        with _lock:
            if _pending is entry:
                _pending = None


class GenerateRequest(BaseModel):
    series: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=200)
    narration: str = Field(min_length=1, max_length=6000)


def _slug(value):
    result = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return result[:64] or "short"


def _wav_duration(path):
    try:
        with wave.open(str(path), "rb") as wav:
            frames = wav.getnframes()
            if path.stat().st_size > 24_000_000 or len(wav.readframes(frames)) != frames * wav.getnchannels() * wav.getsampwidth():
                return 0
            return round(frames / max(1, wav.getframerate()), 2)
    except (OSError, wave.Error, EOFError):
        return 0


def _download_snapshot():
    snapshot = {}
    for directory in _download_dirs:
        try:
            for path in directory.glob("Generated Audio*.wav"):
                stat = path.stat()
                snapshot[path.resolve()] = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            continue
    return snapshot


def _find_new_download(snapshot, started_ns, minimum_duration):
    candidates = []
    for directory in _download_dirs:
        try:
            paths = directory.glob("Generated Audio*.wav")
            for path in paths:
                stat = path.stat()
                identity = path.resolve()
                if stat.st_mtime_ns < started_ns or snapshot.get(identity) == (stat.st_mtime_ns, stat.st_size):
                    continue
                duration = _wav_duration(path)
                if duration >= minimum_duration and stat.st_size <= 24_000_000:
                    candidates.append((stat.st_mtime_ns, path, duration))
        except OSError:
            continue
    if not candidates:
        return None
    if len(candidates) != 1:
        raise RuntimeError("Multiple new voiceovers arrived during generation. Cannot identify this take.")
    _, path, duration = candidates[0]
    return path, duration


@router.post("/generate")
def generate(body: GenerateRequest, request: Request):
    global _cancel_command_id
    _local(request)
    if not _generate_lock.acquire(blocking=False):
        raise HTTPException(409, "Another Enzo voiceover is being generated.")
    with _lock:
        _active.update(running=True, message="Preparing Google AI Studio")
        _cancel_requested.clear()
        _cancel_command_id = None
    minimum_duration = max(5.0, len(body.narration.strip().split()) / 12)
    try:
        _command("prepare", {"narration": body.narration.strip()}, timeout=180)
        with _lock:
            _active["message"] = "Sending the narration to Google AI Studio…"
        download_snapshot = _download_snapshot()
        started_ns = time.time_ns()
        _command("submit", timeout=60)
        with _lock:
            _active["message"] = "AI Studio is generating the Enzo voiceover…"
        try:
            result = _command("capture", timeout=135)
            audio_data = result.get("audio_base64")
            if not isinstance(audio_data, str) or len(audio_data) > 32_000_000:
                raise RuntimeError("Google AI Studio did not return a downloadable audio file.")
            audio = base64.b64decode(audio_data, validate=True)
        except (RuntimeError, ValueError, base64.binascii.Error) as capture_error:
            # Some AI Studio builds only expose their final WAV through the
            # browser download. Adopt a newly written, complete WAV from the
            # user's audio folder rather than leaving the app stuck in retrieval.
            fallback_deadline = time.monotonic() + 60
            downloaded = None
            with _lock:
                _active["message"] = "Recovering the fresh WAV from browser downloads…"
            while time.monotonic() < fallback_deadline and not _cancel_requested.is_set():
                downloaded = _find_new_download(download_snapshot, started_ns, minimum_duration)
                if downloaded:
                    break
                time.sleep(0.25)
            if not downloaded:
                raise RuntimeError("No complete new WAV arrived in Downloads or Documents/audio during this run.") from capture_error
            source, _ = downloaded
            try:
                audio = source.read_bytes()
            except OSError as exc:
                raise RuntimeError("The fresh WAV download could not be read. Check the browser download folder.") from exc
        if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
            raise RuntimeError("The generated file was not WAV audio.")
        with _lock:
            _active["message"] = "Retrieving and checking the WAV…"
        try:
            with wave.open(__import__("io").BytesIO(audio), "rb") as wav:
                duration = round(wav.getnframes() / max(1, wav.getframerate()), 2)
        except (wave.Error, EOFError) as exc:
            raise RuntimeError("The generated WAV file is incomplete.") from exc
        expected_minimum = minimum_duration
        if duration < expected_minimum:
            raise RuntimeError("Google AI Studio returned only a short preview, not the full narration. Nothing was saved.")
        if _cancel_requested.is_set():
            raise RuntimeError("Enzo audio generation was stopped.")
        _root.mkdir(parents=True, exist_ok=True)
        identifier = uuid4().hex
        filename = f"{_slug(body.series)}-short-{_slug(body.title)}-{identifier[:8]}.wav"
        audio_path = _root / filename
        audio_tmp = audio_path.with_suffix(".wav.tmp")
        audio_tmp.write_bytes(audio)
        audio_tmp.replace(audio_path)
        metadata = {"id": identifier, "series": body.series, "title": body.title,
                    "filename": filename, "duration_seconds": duration, "voice": "Enzo",
                    "model": "gemini-3.8-flash-tts"}
        meta_path = _root / f"{identifier}.json"
        meta_tmp = meta_path.with_suffix(".json.tmp")
        meta_tmp.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
        meta_tmp.replace(meta_path)
        return metadata
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc
    finally:
        with _lock:
            _active.update(running=False, message="")
            _cancel_requested.clear()
        _generate_lock.release()


@router.get("/files")
def files(request: Request):
    _local(request)
    if not _root.exists():
        return []
    found = []
    for path in _root.glob("*.json"):
        try:
            item = json.loads(path.read_text())
            if (_root / item.get("filename", "")).is_file():
                found.append(item)
        except (OSError, ValueError, TypeError):
            continue
    return sorted(found, key=lambda item: item.get("id", ""), reverse=True)


def _remove_audio(metadata):
    identifier = metadata.get("id", "")
    if not re.fullmatch(r"[a-f0-9]{32}", identifier):
        return False
    metadata_path = _root / f"{identifier}.json"
    filename = metadata.get("filename", "")
    audio_path = _root / filename
    if audio_path.parent != _root or audio_path.suffix.lower() != ".wav":
        raise HTTPException(400, "Saved audio metadata is invalid.")
    audio_path.unlink(missing_ok=True)
    metadata_path.unlink(missing_ok=True)
    return True


@router.delete("/file/{identifier}")
def delete_file(identifier: str, request: Request):
    _local(request)
    if not re.fullmatch(r"[a-f0-9]{32}", identifier):
        raise HTTPException(404, "Audio file not found.")
    with _lock:
        if _active["running"]:
            raise HTTPException(409, "Wait for Enzo audio generation to finish before deleting saved audio.")
        metadata_path = _root / f"{identifier}.json"
        try:
            metadata = json.loads(metadata_path.read_text())
        except (OSError, ValueError):
            raise HTTPException(404, "Audio file not found.") from None
        _remove_audio(metadata)
    return {"deleted": 1}


@router.delete("/files")
def clear_files(request: Request):
    _local(request)
    with _lock:
        if _active["running"]:
            raise HTTPException(409, "Wait for Enzo audio generation to finish before clearing saved audio.")
        deleted = 0
        if _root.exists():
            for metadata_path in _root.glob("*.json"):
                try:
                    metadata = json.loads(metadata_path.read_text())
                except (OSError, ValueError):
                    continue
                deleted += int(_remove_audio(metadata))
    return {"deleted": deleted}


@router.get("/file/{identifier}")
def file(identifier: str, request: Request):
    _local(request)
    if not re.fullmatch(r"[a-f0-9]{32}", identifier):
        raise HTTPException(404, "Audio file not found.")
    meta_path = _root / f"{identifier}.json"
    try:
        metadata = json.loads(meta_path.read_text())
    except (OSError, ValueError):
        raise HTTPException(404, "Audio file not found.") from None
    path = _root / metadata.get("filename", "")
    if not path.is_file() or path.parent != _root:
        raise HTTPException(404, "Audio file not found.")
    return FileResponse(path, media_type="audio/wav", filename=path.name)
