import logging
import errno
import os
import signal
import subprocess
from queue import Queue
from threading import Lock, Thread
from time import sleep
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from chapter_backup import move_backup
from chapter_operations import ChapterOperations
from desktop import choose_backup_folder, open_folder
import narration
import workflow_activity
from studio_bridge import connection_view, local_request

from downloader import DownloadCancellation, DownloadCancelled, DownloadError, download_batch, download_series
from image_stitch import PAGE_WIDTH, stitch_chapter
from narration import install as install_narration
from panel_detection import detect_panels
from panel_review import PREVIEW_ROWS, image_bytes, open_strip, read_review, save_review, stitched_series, latest_strip, strip_source
from recap_preview import install as install_preview, stop_active_processes
from shorts import install as install_shorts
import enzo_audio
import gemini_handoff
import short_video
from renumber import chapter_folder, chapter_images, directories, downloaded_series, renumber_chapter


from strip_split import OUTPUT_DIR, save_split, split_plan


ROOT = Path(__file__).resolve().parent
DOWNLOADS = ROOT / "data" / "downloads"
app = FastAPI()
chapter_operations = ChapterOperations()
active_progress: tuple[UUID | None, int] = (None, 0)
download_progress_state: tuple[UUID | None, int] = (None, 0)
active_download: tuple[UUID | None, DownloadCancellation] | None = None
chapter_workflow_lock = Lock()
chapter_workflow_jobs = {}
active_chapter_workflow: UUID | None = None
panel_split_jobs = {}
active_panel_split_job: UUID | None = None
system_stop_lock = Lock()
system_stop_started = False


@app.exception_handler(RequestValidationError)
async def request_validation_error_handler(request: Request, exc: RequestValidationError):
    fields = {str(error.get("loc", ("",))[-1]) for error in exc.errors()}
    if "url" in fields:
        message = "Enter a supported Webtoon or Weeb Central series link."
    elif "entries" in fields:
        message = "Add at least one manhwa with a chapter range before starting the queue."
    elif "start" in fields or "end" in fields:
        message = "Enter a valid chapter range. Positions start at 1, and To must be the same as or later than From."
    elif "minimum" in fields or "maximum" in fields:
        message = "Enter valid split heights; the minimum must be no greater than the maximum."
    elif "series" in fields or "chapter" in fields:
        message = "Choose the series and chapter again."
    elif "progress_id" in fields:
        message = "This job link is invalid or expired. Start the action again from Bliss."
    elif "boxes" in fields or "source" in fields:
        message = "The chapter data changed. Reopen the chapter and try again."
    else:
        message = "Bliss did not receive the required information. Reload the page and try again."
    return JSONResponse(status_code=422, content={"detail": message})


class DownloadEntry(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    start: int | None = Field(default=None, ge=1)
    end: int | None = Field(default=None, ge=1)



class DownloadRequest(DownloadEntry):
    progress_id: UUID | None = None


class ChapterWorkflowEntry(DownloadEntry):
    start: int = Field(ge=1)
    end: int = Field(ge=1)


class ChapterWorkflowRequest(BaseModel):
    progress_id: UUID
    entries: list[ChapterWorkflowEntry] = Field(min_length=1)


class BatchDownloadRequest(BaseModel):
    entries: list[DownloadEntry] = Field(min_length=1)
    progress_id: UUID | None = None


@app.get("/api/panels/progress/{progress_id}")
@app.get("/api/stitch/progress/{progress_id}")
def download_progress(progress_id: UUID, response: Response):
    active_id, percent = active_progress
    response.headers["Cache-Control"] = "no-store"
    return {"percent": percent if active_id == progress_id else None}


@app.get("/api/download/progress/{progress_id}")
def download_status(progress_id: UUID, response: Response):
    active_id, percent = download_progress_state
    response.headers["Cache-Control"] = "no-store"
    return {"percent": percent if active_id == progress_id else None}


@app.get("/api/download/active")
def get_active_download(response: Response):
    response.headers["Cache-Control"] = "no-store"
    download = active_download
    if download is None:
        return None
    progress_id, cancellation = download
    active_id, percent = download_progress_state
    return {"id": progress_id, "percent": percent if active_id == progress_id else 0,
            "cancelling": cancellation.cancelled}


@app.get("/api/workflow/active")
def workflow_status(response: Response):
    response.headers["Cache-Control"] = "no-store"
    operations = workflow_activity.active_operations()
    download = get_active_download(response)
    if download:
        operations.append({**download, "stage": "downloader",
                           "label": "Cancelling download" if download["cancelling"] else "Downloading"})
    job = dict(narration.active or {})
    if job.get("running") or job.get("status") == "review":
        total = job.get("total", 0)
        operations.append({"id": job["key"], "stage": "narration",
                           "label": job.get("message") or "Narrating",
                           "series": job.get("series"), "chapter": job.get("chapter"),
                           "percent": 100 * job.get("completed", 0) // total if total else None})
    short = app.state.shorts_activity()
    if short.get("running"):
        operations.append({**short.get("selection", {}), "id": "shorts", "stage": "shorts",
                           "label": short.get("message") or "Creating Short", "percent": short.get("percent")})
    with chapter_workflow_lock:
        job = chapter_workflow_jobs.get(active_chapter_workflow)
        if job and job["status"] == "running":
            step = next((item for item in job["steps"] if item["key"] == job["stage"]), None)
            operations.append({"id": str(job["id"]), "stage": "chapter-workflow",
                               "label": job.get("message") or "Preparing chapter",
                               "series": job.get("series"), "chapter": job.get("chapter"),
                               "percent": step.get("percent") if step else None})
        split_job = panel_split_jobs.get(active_panel_split_job)
        if split_job and split_job["status"] == "running":
            operations.append({"id": str(split_job["id"]), "stage": "split-strip",
                               "label": split_job["message"], "series": split_job["series"],
                               "chapter": split_job["chapter"], "percent": split_job["percent"]})
    return operations


@app.get("/api/system/status")
def system_status(response: Response):
    response.headers["Cache-Control"] = "no-store"
    operations = workflow_status(response)
    connection = connection_view()
    services = [
        {"name": "Bliss background server", "state": "running",
         "details": "Runs downloads, panel work, narration, previews, Shorts, and backups."},
        {"name": "Mac keep-awake helper", "state": "launcher-managed",
         "details": "Open Bliss starts caffeinate to keep the Mac awake; the display may sleep."},
        {"name": "Narration browser connection",
         "state": "connected" if connection["connected"] else "disconnected",
         "details": "Bliss uses the paired browser extension for free AI Studio narration."},
    ]
    for operation in operations:
        location = " · ".join(value for value in (operation.get("series"), operation.get("chapter")) if value)
        services.append({"name": operation.get("label") or operation.get("stage") or "Bliss background work",
                         "state": "running", "details": location or "An app task is active."})
    return {"services": services, "active": operations, "stopping": system_stop_started}


@app.post("/api/system/stop", status_code=202)
def stop_bliss(request: Request):
    global system_stop_started
    local_request(request)
    with system_stop_lock:
        if system_stop_started:
            return {"stopping": True, "message": "Bliss is already stopping."}
        system_stop_started = True

    def stop_server():
        global active_download
        try:
            current = active_download
            if current is not None:
                current[1].cancel()
            narration.cancel.set()
            stop_shorts = getattr(app.state, "stop_shorts", None)
            if stop_shorts is not None:
                stop_shorts()
            stop_active_processes()
            try:
                launcher = subprocess.run(
                    ["/bin/launchctl", "remove", "local.bliss.server"],
                    check=False, capture_output=True, text=True, timeout=5,
                )
                if launcher.returncode:
                    logging.warning("Could not remove Bliss launch job: %s", launcher.stderr.strip())
            except (OSError, subprocess.SubprocessError):
                logging.warning("Could not remove Bliss launch job before shutdown", exc_info=True)
            sleep(0.35)
            os.kill(os.getpid(), signal.SIGTERM)
            sleep(2)
        except Exception:
            logging.exception("Graceful Bliss shutdown failed; forcing shutdown")
        finally:
            os._exit(0)

    try:
        Thread(target=stop_server, name="bliss-system-stop", daemon=True).start()
    except RuntimeError as exc:
        system_stop_started = False
        logging.exception("Could not start Bliss shutdown")
        raise HTTPException(503, "Bliss could not start the stop process. Restart Bliss and try again.") from exc
    return {"stopping": True, "message": "Bliss is stopping all work and closing its background server."}


@app.post("/api/download/cancel/{progress_id}", status_code=204)
def cancel_download(progress_id: UUID):
    with chapter_workflow_lock:
        job = chapter_workflow_jobs.get(progress_id)
        if job and job.get("can_cancel_download") is False:
            raise HTTPException(409, "This range has started chapter preparation and can no longer be cancelled safely.")
    download = active_download
    if download is None or download[0] != progress_id or not download[1].cancel():
        raise HTTPException(409, "This download is no longer running.")
    return Response(status_code=204)


def chapter_workflow_snapshot(progress_id):
    with chapter_workflow_lock:
        job = chapter_workflow_jobs.get(progress_id)
        return dict(job) if job else None


def chapter_workflow_error(stage, error):
    if isinstance(error, HTTPException):
        detail = error.detail
        return detail if isinstance(detail, str) else f"Bliss could not finish {stage}. Check the selected chapters and try again."
    if isinstance(error, ValueError):
        return str(error)
    if isinstance(error, OSError) and error.errno == errno.ENOSPC:
        return "Your Mac is out of storage space. Free some space, then retry chapter preparation."
    if isinstance(error, OSError):
        return f"Bliss could not read or save files while {stage}. Check the chapter folder and available storage, then retry."
    if isinstance(error, MemoryError):
        return "Your Mac ran low on memory while preparing this chapter. Close other apps and retry."
    return f"Bliss hit a problem while {stage}. Your downloaded pages are kept; retry this range, and contact support if it repeats."


@app.get("/api/workflow/prepare/active")
def active_chapter_workflow_status(response: Response):
    response.headers["Cache-Control"] = "no-store"
    with chapter_workflow_lock:
        job = chapter_workflow_jobs.get(active_chapter_workflow)
        return dict(job) if job and job["status"] == "running" else None


@app.get("/api/workflow/prepare/{progress_id}")
def chapter_workflow_status(progress_id: UUID, response: Response):
    response.headers["Cache-Control"] = "no-store"
    job = chapter_workflow_snapshot(progress_id)
    if job is None:
        raise HTTPException(404, "This chapter workflow has expired.")
    return job


@app.post("/api/workflow/prepare", status_code=202)
def start_chapter_workflow(request: ChapterWorkflowRequest, background_tasks: BackgroundTasks):
    global active_chapter_workflow
    if any(entry.end < entry.start for entry in request.entries):
        raise HTTPException(422, "For each manhwa, To must be the same as or later than From.")
    with chapter_workflow_lock:
        active = chapter_workflow_jobs.get(active_chapter_workflow)
        if active and active["status"] == "running":
            raise HTTPException(409, "Bliss is already preparing a chapter.")
        job = {
            "id": request.progress_id, "status": "running", "stage": "download",
            "message": "Starting download queue", "series": None, "chapter": None,
            "chapters": [], "queue_index": 0, "queue_total": len(request.entries),
            "queue": [
                {"url": entry.url, "start": entry.start, "end": entry.end, "status": "pending", "series": None}
                for entry in request.entries
            ],
            "results": [], "steps": [
                {"key": "download", "label": "Download", "status": "running", "percent": 0},
                {"key": "renumber", "label": "Renumber pages", "status": "pending", "percent": 0},
                {"key": "stitch", "label": "Stitch chapter", "status": "pending", "percent": 0},
                {"key": "detect", "label": "Detect panels", "status": "pending", "percent": 0},
            ],
            "can_cancel_download": True,
            "error": None,
        }
        chapter_workflow_jobs[request.progress_id] = job
        active_chapter_workflow = request.progress_id
        for old_id in list(chapter_workflow_jobs):
            if old_id != active_chapter_workflow and chapter_workflow_jobs[old_id]["status"] != "running":
                del chapter_workflow_jobs[old_id]
    background_tasks.add_task(run_chapter_workflow, request)
    return job


@app.post("/api/download")
def download(request: DownloadRequest):
    return run_download(request.progress_id, lambda report, cancel: download_series(
        request.url, request.start, request.end, DOWNLOADS, report_progress=report, cancellation=cancel,
    ))


@app.post("/api/download/batch")
def batch_download(request: BatchDownloadRequest):
    def run(report, cancel):
        results = download_batch(request.entries, DOWNLOADS, report_progress=report, cancellation=cancel)
        return {"chapters": sum(result["chapters"] for result in results),
                "series": len({result["folder"] for result in results}),
                "folder": results[0]["folder"] if len(results) == 1 else None}

    return run_download(request.progress_id, run)


def run_download(progress_id, operation):
    global active_download
    chapter_operations.acquire_download()
    cancellation = DownloadCancellation(chapter_operations.reserve_download_series)
    progress_id = progress_id or uuid4()

    def report_progress(percent):
        global download_progress_state
        download_progress_state = (progress_id, percent)

    try:
        report_progress(0)
        active_download = (progress_id, cancellation)
        return operation(report_progress, cancellation)
    except DownloadCancelled:
        return {"cancelled": True}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except DownloadError as exc:
        raise HTTPException(502, str(exc)) from exc
    except OSError as exc:
        logging.exception("Could not save downloaded chapters")
        if exc.errno == errno.ENOSPC:
            message = "Your Mac is out of storage space. Free some space, then retry the download. Completed chapters are kept."
        else:
            message = "Bliss could not save a chapter. Check the downloads folder and available storage, then retry. Completed chapters are kept."
        raise HTTPException(500, message) from exc
    finally:
        active_download = None
        chapter_operations.release_download()


class OpenFolderRequest(BaseModel):
    pass


@app.post("/api/download/open-folder", status_code=204)
def open_download_folder(request: OpenFolderRequest):
    folder = DOWNLOADS.resolve()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        open_folder(folder)
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(500, "Could not open the download folder.") from exc
    return Response(status_code=204)


class ChapterSelection(BaseModel):
    series: str
    chapter: str


class ChapterRange(ChapterSelection):
    end_chapter: str | None = None
    progress_id: UUID | None = None


def selected_chapters(request):
    start = chapter_folder(DOWNLOADS, request.series, request.chapter)
    end = chapter_folder(DOWNLOADS, request.series, request.end_chapter or request.chapter)
    chapters = [folder for folder in directories(start.parent) if chapter_images(folder)]
    if start not in chapters or end not in chapters:
        raise ValueError("Choose chapters that contain images.")
    first, last = chapters.index(start), chapters.index(end)
    if first > last:
        raise ValueError("Choose an end chapter at or after the start chapter.")
    return chapters[first:last + 1]


def process_chapters(request, action, operation, *, progress_id=None):
    global active_progress
    chapter_operations.acquire("stitching chapters" if operation == "stitch" else "renumbering pages")
    try:
        if progress_id is not None:
            active_progress = (progress_id, 0)
        chapters = selected_chapters(request)
        results = []
        for folder in chapters:
            try:
                if progress_id is None:
                    result = action(folder)
                else:
                    def report_progress(fraction):
                        global active_progress
                        # Reserve the last part of each chapter for writing its PDF.
                        percent = int(100 * (len(results) + 0.99 * fraction) / len(chapters))
                        active_progress = (progress_id, percent)
                        workflow_activity.report(progress_id, percent)

                    result = action(folder, report_progress=report_progress)
                results.append(result)
                if progress_id is not None:
                    active_progress = (progress_id, 100 * len(results) // len(chapters))
            except ValueError as exc:
                raise HTTPException(400, f"{folder.name}: {exc} ({len(results)} chapters finished.)") from exc
            except (OSError, RuntimeError) as exc:
                if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
                    message = "Your Mac is out of storage space. Free some space, then retry."
                elif isinstance(exc, OSError):
                    message = "Bliss could not read or write this chapter. Check the chapter folder and available storage, then retry."
                else:
                    message = "Bliss hit a problem while processing this chapter. Retry it; completed chapters are listed above."
                raise HTTPException(500, f"{folder.name}: {message} {len(results)} chapters finished.") from exc
        return results
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        chapter_operations.release()


@app.get("/api/stitch/series")
def stitch_series():
    return downloaded_series(DOWNLOADS)


@app.post("/api/stitch/open-folder", status_code=204)
def open_stitch_folder(request: ChapterSelection):
    try:
        folder = chapter_folder(DOWNLOADS, request.series, request.chapter)
        open_folder(folder)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(500, "Could not open the chapter folder.") from exc
    return Response(status_code=204)


@app.post("/api/stitch/renumber")
@workflow_activity.track("stitch", "Renumbering pages")
def stitch_renumber(request: ChapterRange):
    results = process_chapters(request, renumber_chapter, "renumber")
    response = {key: sum(result[key] for result in results) for key in ("images", "renamed")}
    if request.end_chapter is not None:
        response["chapters"] = len(results)
    return response


@app.post("/api/stitch/create")
@workflow_activity.track("stitch", "Stitching chapters")
def create_stitch(request: ChapterRange):
    files = process_chapters(request, stitch_chapter, "stitch", progress_id=request.progress_id)
    return {"chapters": len(files), "files": files}



class PanelDetection(ChapterSelection):
    source: str
    progress_id: UUID


class PanelEdit(ChapterSelection):
    source: str
    boxes: list[tuple[int, int, int, int]] = Field(max_length=5000)


class PanelSaveAndSplit(PanelEdit):
    minimum: int = Field(default=1200, ge=1, le=100_000)
    maximum: int = Field(default=3000, ge=1, le=100_000)


def panel_metadata(strip, source, boxes):
    return {"source": source, "height": strip.height, "width": PAGE_WIDTH,
            "tile_height": PREVIEW_ROWS, "boxes": boxes}


@app.get("/api/panels/series")
def panel_series():
    return stitched_series(DOWNLOADS)


def ready_series(stage):
    result = []
    for series in directories(DOWNLOADS):
        chapters = []
        ranges = []
        contiguous = []
        for folder in directories(series):
            try:
                path = latest_strip(folder)
                if path is None and not chapter_images(folder):
                    continue
                source = strip_source(path) if path is not None else None
                boxes = read_review(folder, source) if source is not None else None
                if boxes is None:
                    raise ValueError("Missing panels")
                if stage != "split":
                    narration.identify(folder)
                    if not narration.available_splits(folder, source, boxes):
                        raise ValueError("Missing split images")
                if stage == "preview":
                    narration.accepted_selection(DOWNLOADS, series.name, folder.name)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                contiguous = []
                continue
            chapters.append(folder.name)
            if not contiguous:
                contiguous = []
                ranges.append(contiguous)
            contiguous.append(folder.name)
        if chapters:
            entry = {"name": series.name, "chapters": chapters}
            if stage == "preview":
                entry["ranges"] = ranges
            result.append(entry)
    return result


@app.get("/api/split/series")
def split_series():
    return ready_series("split")


@app.get("/api/narration/series")
def narration_series():
    return ready_series("narration")


@app.get("/api/preview/series")
def preview_series():
    return ready_series("preview")


@app.get("/api/panels/chapter")
def panel_chapter(series: str, chapter: str):
    try:
        folder = chapter_folder(DOWNLOADS, series, chapter)
        with open_strip(folder) as (strip, source):
            return panel_metadata(strip, source, read_review(folder, source))
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/panels/tile/{index}")
def panel_tile(index: int, series: str, chapter: str, source: str):
    try:
        folder = chapter_folder(DOWNLOADS, series, chapter)
        with open_strip(folder, source) as (strip, _):
            top = index * PREVIEW_ROWS
            if not 0 <= top < strip.height:
                raise HTTPException(404)
            with strip.image(top, min(strip.height, top + PREVIEW_ROWS)) as image:
                return Response(image_bytes(image, "JPEG", quality=90), media_type="image/jpeg",
                                headers={"Cache-Control": "private, max-age=86400"})
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/panels/detect")
@workflow_activity.track("panels", "Detecting panels")
def panel_detect(request: PanelDetection):
    global active_progress
    try:
        folder = chapter_folder(DOWNLOADS, request.series, request.chapter)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    chapter_operations.acquire_detection(folder.parent, request.chapter)

    def report(percent):
        global active_progress
        active_progress = (request.progress_id, percent)
        workflow_activity.report(request.progress_id, percent)

    try:
        report(0)
        with open_strip(folder, request.source, exact=True) as (strip, source):
            prior = read_review(folder, source)
            if prior is not None:
                return panel_metadata(strip, source, prior)
            boxes = detect_panels(strip, ROOT / "models", report)
            save_review(folder, source, boxes)
            report(100)
            return panel_metadata(strip, source, boxes)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logging.getLogger(__name__).exception("Panel detection failed")
        if isinstance(exc, MemoryError):
            message = "Your Mac ran low on memory while detecting panels. Close other apps and retry this chapter."
        elif isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            message = "Your Mac is out of storage space. Free some space, then retry panel detection."
        elif isinstance(exc, OSError):
            message = "Bliss could not read the chapter artwork or detector files. Check that both are still available, then retry."
        else:
            message = "Panel detection stopped unexpectedly. Reopen the chapter and retry; saved edits are kept."
        raise HTTPException(500, message) from exc
    finally:
        chapter_operations.release_detection()


@app.put("/api/panels/chapter", status_code=204)
@workflow_activity.track("panels", "Saving panel review")
def panel_save(request: PanelEdit):
    try:
        folder = chapter_folder(DOWNLOADS, request.series, request.chapter)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    lock_key = chapter_operations.acquire_review("saving panel edits", folder.parent, folder.name)
    try:
        with open_strip(folder, request.source) as (strip, source):
            if any(not (0 <= x1 < x2 <= PAGE_WIDTH and 0 <= y1 < y2 <= strip.height)
                   for x1, y1, x2, y2 in request.boxes):
                raise ValueError("One or more panels extend beyond the strip.")
            boxes = sorted(request.boxes, key=lambda box: (box[1], box[0]))
            save_review(folder, source, boxes)
            return Response(status_code=204)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (OSError, RuntimeError) as exc:
        logging.getLogger(__name__).exception("Could not write panel review")
        raise HTTPException(500, "Could not save the panel review.") from exc
    finally:
        chapter_operations.release_review(lock_key)


@app.put("/api/panels/chapter/save-and-split", status_code=202)
def panel_save_and_split(request: PanelSaveAndSplit, background_tasks: BackgroundTasks):
    global active_panel_split_job
    with chapter_workflow_lock:
        active = panel_split_jobs.get(active_panel_split_job)
        if active and active["status"] == "running":
            raise HTTPException(409, "Bliss is already splitting a chapter.")
        job_id = uuid4()
        job = {"id": job_id, "status": "running", "stage": "save", "percent": 0,
               "series": request.series, "chapter": request.chapter,
               "message": "Saving panel edits", "sections": None, "folder": None, "error": None}
        panel_split_jobs[job_id] = job
        active_panel_split_job = job_id
        for old_id in list(panel_split_jobs):
            if old_id != active_panel_split_job and panel_split_jobs[old_id]["status"] != "running":
                del panel_split_jobs[old_id]
    try:
        panel_save(PanelEdit(series=request.series, chapter=request.chapter,
                             source=request.source, boxes=request.boxes))
    except Exception:
        with chapter_workflow_lock:
            panel_split_jobs[job_id]["status"] = "failed"
            panel_split_jobs[job_id]["message"] = "Could not save panel edits"
        raise
    background_tasks.add_task(run_panel_split_job, job_id, request)
    return dict(job)


@app.get("/api/panels/split-progress/{progress_id}")
def panel_split_progress(progress_id: UUID, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with chapter_workflow_lock:
        job = panel_split_jobs.get(progress_id)
        if job is None:
            raise HTTPException(404, "This split job has expired.")
        return dict(job)


class StripSplit(ChapterSelection):
    minimum: int = Field(ge=1, le=100_000)
    maximum: int = Field(ge=1, le=100_000)
    preview_id: str | None = None


def process_split(request: StripSplit, *, save=False):
    try:
        folder = chapter_folder(DOWNLOADS, request.series, request.chapter)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    chapter_lock = chapter_operations.acquire_chapter(
        "saving split images" if save else "finding split points", folder.parent, folder.name
    )
    try:
        with open_strip(folder, exact=True) as (strip, source):
            boxes = read_review(folder, source)
            if boxes is None:
                raise ValueError("Detect and save the chapter panels first.")
            plan = split_plan(strip, source, boxes, request.minimum, request.maximum)
            if save:
                if plan["id"] != request.preview_id:
                    raise HTTPException(409, "The chapter or panel edits changed. Preview the cuts again.")
                plan["folder"] = str(save_split(folder, strip, boxes, plan))
            return {**plan, "boxes": boxes, "tile_height": PREVIEW_ROWS}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (OSError, RuntimeError) as exc:
        logging.getLogger(__name__).exception("Could not split the chapter strip")
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            message = "Your Mac is out of storage space. Free some space, then save the split again."
        elif isinstance(exc, OSError):
            message = "Bliss could not read the strip or save the split images. Check the chapter folder, then retry."
        else:
            message = "Bliss hit a problem while creating the split images. Your panel edits are still saved; try again."
        raise HTTPException(500, message) from exc
    finally:
        chapter_operations.release_chapter(chapter_lock)


@app.post("/api/split/preview")
@workflow_activity.track("split-strip", "Finding cuts")
def preview_split(request: StripSplit):
    return process_split(request)


@app.post("/api/split/save")
@workflow_activity.track("split-strip", "Saving split images")
def commit_split(request: StripSplit):
    return process_split(request, save=True)


def update_panel_split_job(progress_id, **changes):
    with chapter_workflow_lock:
        job = panel_split_jobs.get(progress_id)
        if job is not None:
            job.update(changes)


def run_panel_split_job(progress_id, request):
    def report(percent):
        stage = "planning" if percent < 60 else "writing"
        message = "Finding safe split points" if stage == "planning" else "Writing split images"
        update_panel_split_job(progress_id, stage=stage, percent=int(percent), message=message)

    try:
        folder = chapter_folder(DOWNLOADS, request.series, request.chapter)
        chapter_lock = chapter_operations.acquire_chapter(
            "splitting saved panel edits", folder.parent, folder.name
        )
        try:
            with open_strip(folder, request.source, exact=True) as (strip, source):
                boxes = read_review(folder, source)
                if boxes is None:
                    raise ValueError("Panel edits were saved, but this chapter no longer has a stitched strip.")
                expected = sorted((tuple(box) for box in request.boxes), key=lambda box: (box[1], box[0]))
                if [tuple(box) for box in boxes] != expected:
                    raise ValueError("Panel edits changed before splitting started. Save the latest edits again.")
                update_panel_split_job(progress_id, stage="planning", percent=0,
                                       message="Finding safe split points")
                plan = split_plan(strip, source, boxes, request.minimum, request.maximum,
                                  report_progress=report)
                update_panel_split_job(progress_id, stage="writing", percent=60,
                                       message=f"Writing {len(plan['sections'])} split images")
                destination = save_split(folder, strip, boxes, plan, report_progress=report)
        finally:
            chapter_operations.release_chapter(chapter_lock)
        update_panel_split_job(progress_id, status="complete", stage="complete", percent=100,
                               message=f"Saved {len(plan['sections'])} split images",
                               sections=len(plan["sections"]), folder=str(destination))
    except Exception as exc:
        if isinstance(exc, HTTPException):
            detail = exc.detail
        elif isinstance(exc, ValueError):
            detail = str(exc)
        elif isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            detail = "Your Mac is out of storage space. Free some space, then save the split again."
        elif isinstance(exc, MemoryError):
            detail = "Your Mac ran low on memory while creating the split. Close other apps and try again."
        else:
            detail = "Bliss could not finish splitting this chapter. Your saved panel edits are kept; try again."
        logging.getLogger(__name__).exception("Automatic panel splitting failed")
        update_panel_split_job(progress_id, status="failed", stage="failed",
                               message="Panel edits were saved, but splitting failed",
                               error=detail or "Could not split this chapter.")


class SplitFolder(ChapterSelection):
    revision: str = Field(pattern=r"^[0-9a-f]{16}$")


@app.post("/api/split/open-folder", status_code=204)
def open_split_folder(request: SplitFolder):
    try:
        chapter = chapter_folder(DOWNLOADS, request.series, request.chapter)
        root = chapter / OUTPUT_DIR
        folder = root / request.revision
        if root.is_symlink() or folder.is_symlink() or not (folder / "manifest.json").is_file():
            raise ValueError("Save the split images first.")
        open_folder(folder)
        return Response(status_code=204)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(500, "Could not open the split image folder.") from exc


class BackupBatch(BaseModel):
    entries: list[ChapterRange] = Field(min_length=1)


@app.post("/api/backup/create")
@workflow_activity.track("backup", "Backing up chapters")
def backup_chapters(body: ChapterRange, request: Request):
    result = run_backup([body], request)
    return result[0] if isinstance(result, list) else result


@app.post("/api/backup/batch")
@workflow_activity.track("backup", "Backing up chapters")
def backup_batch(body: BackupBatch, request: Request):
    return run_backup(body.entries, request)


def run_backup(entries, request):
    local_request(request)
    try:
        choice = choose_backup_folder()
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(500, "Could not open the destination picker.") from exc
    if not choice:
        return Response(status_code=204)
    destination = Path(choice).resolve()
    if destination.is_relative_to(DOWNLOADS.resolve()):
        raise HTTPException(400, "Choose a folder outside Bliss downloads.")
    chapter_operations.acquire("backing up chapters")
    try:
        with narration.state_lock:
            if narration.active and narration.active["running"]:
                raise HTTPException(409, "Wait for the current narration to finish.")
            selections = [selected_chapters(entry) for entry in entries]
            seen = set()
            for chapters in selections:
                if seen.intersection(chapters):
                    raise ValueError("Backup ranges overlap. Select each chapter once.")
                seen.update(chapters)
            results = []
            for entry, chapters in zip(entries, selections):
                try:
                    target, checkpoint = move_backup(chapters, destination)
                except (ValueError, OSError) as exc:
                    raise ValueError(f"{entry.series}: {exc} ({len(results)} archives completed.)") from exc
                results.append({"file": target.name, "location": str(target.parent), "checkpoint": checkpoint})
        return results
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except OSError as exc:
        logging.exception("Could not archive the selected chapters")
        if exc.errno == errno.ENOSPC:
            message = "Your Mac is out of storage space. Free some space, then check the Backup page before trying again."
        else:
            message = "Bliss could not finish the backup. Check the Backup page and destination folder before trying again."
        raise HTTPException(500, message) from exc
    finally:
        chapter_operations.release()


def update_chapter_workflow(progress_id, *, stage=None, percent=None, message=None,
                            status=None, series=None, chapter=None, chapters=None, error=None,
                            can_cancel_download=None, queue_index=None, queue=None, results=None):
    with chapter_workflow_lock:
        job = chapter_workflow_jobs.get(progress_id)
        if job is None:
            return
        if stage is not None:
            job["stage"] = stage
        if message is not None:
            job["message"] = message
        if series is not None:
            job["series"] = series
        if chapter is not None:
            job["chapter"] = chapter
        if chapters is not None:
            job["chapters"] = chapters
        if can_cancel_download is not None:
            job["can_cancel_download"] = can_cancel_download
        if queue_index is not None:
            job["queue_index"] = queue_index
        if queue is not None:
            job["queue"] = queue
        if results is not None:
            job["results"] = results
        if error is not None:
            job["error"] = error
        if status is not None:
            job["status"] = status
        if percent is not None:
            current = job["stage"]
            for step in job["steps"]:
                if step["key"] == current:
                    step["percent"] = max(0, min(100, int(percent)))
                    break


def update_chapter_workflow_step(progress_id, key, percent):
    with chapter_workflow_lock:
        job = chapter_workflow_jobs.get(progress_id)
        if job is None:
            return
        value = max(0, min(100, int(percent)))
        for step in job["steps"]:
            if step["key"] == key:
                step["percent"] = value
                step["status"] = "complete" if value == 100 else "running"
                return


def begin_chapter_workflow_step(progress_id, stage, message):
    with chapter_workflow_lock:
        job = chapter_workflow_jobs.get(progress_id)
        if job is None:
            return
        for step in job["steps"]:
            if step["key"] == job["stage"] and step["status"] == "running":
                step["status"] = "complete"
                step["percent"] = 100
            if step["key"] == stage:
                step["status"] = "running"
        job["stage"] = stage
        job["message"] = message


def run_chapter_workflow(request):
    progress_id = request.progress_id
    results = []
    total_prepared = 0
    queue_state = [dict(start=entry.start, end=entry.end, status="pending", series=None)
                   for entry in request.entries]

    for queue_index, entry in enumerate(request.entries, start=1):
        chapter_total = entry.end - entry.start + 1
        completed_chapters = Queue()
        finished = object()
        received = []
        processed = []
        preparation_errors = []
        preparation_stage = ["renumber"]
        queue_state[queue_index - 1] = {**queue_state[queue_index - 1], "status": "running"}
        update_chapter_workflow(progress_id, stage="download", percent=0,
                                queue_index=queue_index, queue=queue_state, chapters=[], chapter=None,
                                can_cancel_download=True,
                                message=f"Manhwa {queue_index} of {len(request.entries)} · starting download")
        with chapter_workflow_lock:
            job = chapter_workflow_jobs.get(progress_id)
            if job:
                for step in job["steps"]:
                    step.update(status="pending", percent=0)
                job["steps"][0]["status"] = "running"

        def prepare_completed_chapters():
            counts = {"renumber": 0, "stitch": 0, "detect": 0}
            while True:
                item = completed_chapters.get()
                if item is finished:
                    return
                folder, index = item
                try:
                    folder = folder.resolve()
                    if not folder.is_relative_to(DOWNLOADS.resolve()):
                        raise ValueError("A downloaded chapter is outside Bliss downloads.")
                    update_chapter_workflow(progress_id, series=folder.parent.name, chapter=folder.name,
                                            stage="renumber", queue=queue_state,
                                            message=(f"Manhwa {queue_index} of {len(request.entries)} · "
                                                     f"{folder.parent.name} · renumbering {index} of {chapter_total}"))
                    preparation_stage[0] = "renumber"
                    chapter_lock = chapter_operations.acquire_downloaded_chapter(
                        f"preparing {folder.name}", folder
                    )
                    try:
                        renumbered = renumber_chapter(folder)
                        counts["renumber"] += 1
                        update_chapter_workflow_step(progress_id, "renumber", 100 * counts["renumber"] / chapter_total)

                        update_chapter_workflow(progress_id, stage="stitch",
                                                message=(f"Manhwa {queue_index} of {len(request.entries)} · "
                                                         f"{folder.parent.name} · stitching {index} of {chapter_total}"))
                        preparation_stage[0] = "stitch"
                        if renumbered["renamed"] or latest_strip(folder) is None:
                            def report_stitch(fraction, done=counts["stitch"]):
                                update_chapter_workflow_step(
                                    progress_id, "stitch", 100 * (done + fraction) / chapter_total
                                )

                            stitch_chapter(folder, report_progress=report_stitch)
                        counts["stitch"] += 1
                        update_chapter_workflow_step(progress_id, "stitch", 100 * counts["stitch"] / chapter_total)

                        update_chapter_workflow(progress_id, stage="detect",
                                                message=(f"Manhwa {queue_index} of {len(request.entries)} · "
                                                         f"{folder.parent.name} · detecting panels {index} of {chapter_total}"))
                        preparation_stage[0] = "detect"
                        with open_strip(folder, exact=True) as (strip, source):
                            prior = read_review(folder, source)
                            if prior is None:
                                def report_detection(percent, done=counts["detect"]):
                                    update_chapter_workflow_step(
                                        progress_id, "detect", 100 * (done + percent / 100) / chapter_total
                                    )

                                boxes = detect_panels(strip, ROOT / "models", report_detection)
                                save_review(folder, source, boxes)
                        counts["detect"] += 1
                        update_chapter_workflow_step(progress_id, "detect", 100 * counts["detect"] / chapter_total)
                        processed.append(folder.name)
                    finally:
                        chapter_operations.release_chapter(chapter_lock)
                except Exception as exc:
                    preparation_errors.append((exc, preparation_stage[0]))
                    return

        processor = Thread(target=prepare_completed_chapters, name="bliss-chapter-preparer", daemon=True)
        try:
            processor.start()
        except RuntimeError as exc:
            logging.exception("Could not start chapter preparation worker")
            update_chapter_workflow(progress_id, status="failed",
                                    error="Bliss could not start chapter preparation. Restart Bliss and try again.",
                                    message="Could not start chapter preparation")
            with chapter_workflow_lock:
                job = chapter_workflow_jobs.get(progress_id)
                if job:
                    job["steps"][0]["status"] = "failed"
            return

        def download_operation(report, cancellation):
            def report_download(percent):
                report(percent)
                update_chapter_workflow_step(progress_id, "download", percent)

            def chapter_ready(folder, index, total):
                if folder.name not in received:
                    received.append(folder.name)
                queue_state[queue_index - 1] = {
                    **queue_state[queue_index - 1], "series": folder.parent.name,
                    "chapters_received": len(received),
                }
                update_chapter_workflow(progress_id, series=folder.parent.name,
                                        chapter=folder.name, chapters=list(received), queue=queue_state,
                                        can_cancel_download=False,
                                        message=(f"Manhwa {queue_index} of {len(request.entries)} · "
                                                 f"{folder.parent.name} · downloaded {index} of {total}; preparing {folder.name}"))
                completed_chapters.put((folder, index))

            return download_series(entry.url, entry.start, entry.end, DOWNLOADS,
                                   report_progress=report_download, cancellation=cancellation,
                                   on_chapter_complete=chapter_ready)

        downloaded = None
        download_error = None
        try:
            downloaded = run_download(progress_id, download_operation)
        except Exception as exc:
            download_error = exc
        finally:
            if downloaded is not None and not downloaded.get("cancelled"):
                update_chapter_workflow_step(progress_id, "download", 100)
            completed_chapters.put(finished)
            processor.join()

        failure_stage = None
        if preparation_errors:
            failure, failure_stage = preparation_errors[0]
        else:
            failure = download_error
            if download_error is not None:
                failure_stage = "download"
        if failure is not None:
            snapshot = chapter_workflow_snapshot(progress_id) or {}
            failed_stage = failure_stage or snapshot.get("stage", "download")
            detail = chapter_workflow_error(failed_stage, failure)
            queue_state[queue_index - 1] = {
                **queue_state[queue_index - 1], "status": "failed", "chapters_prepared": len(processed),
            }
            update_chapter_workflow(progress_id, queue=queue_state, status="failed", error=detail,
                                    message=f"Stopped during {failed_stage} for manhwa {queue_index} of {len(request.entries)}")
            with chapter_workflow_lock:
                job = chapter_workflow_jobs.get(progress_id)
                if job:
                    for step in job["steps"]:
                        if step["key"] == failed_stage:
                            step["status"] = "failed"
                            break
            return
        if downloaded and downloaded.get("cancelled"):
            queue_state[queue_index - 1] = {**queue_state[queue_index - 1], "status": "cancelled",
                                            "chapters_prepared": len(processed)}
            update_chapter_workflow(progress_id, queue=queue_state, status="cancelled",
                                    message=f"Download cancelled during manhwa {queue_index} of {len(request.entries)}")
            with chapter_workflow_lock:
                job = chapter_workflow_jobs.get(progress_id)
                if job:
                    for step in job["steps"]:
                        if step["status"] == "running":
                            step["status"] = "cancelled"
            return
        if len(processed) != chapter_total:
            queue_state[queue_index - 1] = {**queue_state[queue_index - 1], "status": "failed",
                                            "chapters_prepared": len(processed)}
            update_chapter_workflow(progress_id, queue=queue_state, status="failed",
                                    error=f"Only {len(processed)} of {chapter_total} chapters were prepared.",
                                    message=f"Preparation stopped for manhwa {queue_index} of {len(request.entries)}")
            return

        series_name = received and queue_state[queue_index - 1].get("series")
        results.append({"series": series_name, "chapters": list(received), "first_chapter": received[0]})
        total_prepared += len(processed)
        queue_state[queue_index - 1] = {**queue_state[queue_index - 1], "status": "complete",
                                        "chapters_prepared": len(processed)}
        update_chapter_workflow(progress_id, queue=queue_state, results=list(results),
                                chapters=list(received), can_cancel_download=False,
                                message=f"Finished {series_name} · {queue_index} of {len(request.entries)} manhwa complete")

    total_chapters = sum(entry.end - entry.start + 1 for entry in request.entries)
    update_chapter_workflow(progress_id, stage="complete", percent=100, status="complete",
                            results=results,
                            message=(f"Ready: {len(results)} manhwa and {total_prepared} chapters "
                                     f"downloaded, stitched, and detected ({total_chapters} chapters requested)."))
    with chapter_workflow_lock:
        job = chapter_workflow_jobs.get(progress_id)
        if job:
            job["stage"] = "complete"
            job["can_cancel_download"] = False
            for step in job["steps"]:
                step["status"] = "complete"
                step["percent"] = 100


install_narration(app, DOWNLOADS)
install_preview(app, DOWNLOADS, lock=chapter_operations)
install_shorts(app, DOWNLOADS, lock=chapter_operations)
gemini_handoff.install(app, DOWNLOADS)
app.include_router(enzo_audio.router)
short_video.install(app, DOWNLOADS, lock=chapter_operations)
app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True))
