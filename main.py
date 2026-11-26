import logging
import subprocess
from threading import Lock
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from chapter_backup import move_backup
from chapter_operations import ChapterOperations
from desktop import choose_backup_folder, open_folder
import narration
import workflow_activity
from studio_bridge import local_request

from downloader import DownloadCancellation, DownloadCancelled, DownloadError, download_batch, download_series
from image_stitch import PAGE_WIDTH, stitch_chapter
from narration import install as install_narration
from panel_detection import detect_panels
from panel_review import PREVIEW_ROWS, image_bytes, open_strip, read_review, save_review, stitched_series, latest_strip, strip_source
from recap_preview import install as install_preview
from shorts import install as install_shorts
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


class DownloadEntry(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    start: int | None = Field(default=None, ge=1)
    end: int | None = Field(default=None, ge=1)



class DownloadRequest(DownloadEntry):
    progress_id: UUID | None = None


class ChapterWorkflowRequest(DownloadEntry):
    progress_id: UUID
    start: int = Field(ge=1)
    end: int = Field(ge=1)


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


@app.post("/api/download/cancel/{progress_id}", status_code=204)
def cancel_download(progress_id: UUID):
    download = active_download
    if download is None or download[0] != progress_id or not download[1].cancel():
        raise HTTPException(409, "This download is no longer running.")
    return Response(status_code=204)


def chapter_workflow_snapshot(progress_id):
    with chapter_workflow_lock:
        job = chapter_workflow_jobs.get(progress_id)
        return dict(job) if job else None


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
    with chapter_workflow_lock:
        active = chapter_workflow_jobs.get(active_chapter_workflow)
        if active and active["status"] == "running":
            raise HTTPException(409, "Bliss is already preparing a chapter.")
        job = {
            "id": request.progress_id, "status": "running", "stage": "download",
            "message": "Starting download", "series": None, "chapter": None,
            "chapters": [], "steps": [
                {"key": "download", "label": "Download", "status": "running", "percent": 0},
                {"key": "renumber", "label": "Renumber pages", "status": "pending", "percent": 0},
                {"key": "stitch", "label": "Stitch chapter", "status": "pending", "percent": 0},
                {"key": "detect", "label": "Detect panels", "status": "pending", "percent": 0},
            ],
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
        raise HTTPException(500, "Could not save the downloaded chapters.") from exc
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
                raise HTTPException(500, f"Could not {operation} {folder.name}. {len(results)} chapters finished.") from exc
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
        raise HTTPException(500, "Could not detect panels in this chapter.") from exc
    finally:
        chapter_operations.release_detection()


@app.put("/api/panels/chapter", status_code=204)
@workflow_activity.track("panels", "Saving panel review")
def panel_save(request: PanelEdit):
    chapter_operations.acquire("saving panel edits")
    try:
        folder = chapter_folder(DOWNLOADS, request.series, request.chapter)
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
        chapter_operations.release()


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
    chapter_operations.acquire("saving split images" if save else "finding split points")
    try:
        folder = chapter_folder(DOWNLOADS, request.series, request.chapter)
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
        raise HTTPException(500, "Could not split the chapter strip.") from exc
    finally:
        chapter_operations.release()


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
        chapter_operations.acquire("splitting saved panel edits")
        try:
            folder = chapter_folder(DOWNLOADS, request.series, request.chapter)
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
            chapter_operations.release()
        update_panel_split_job(progress_id, status="complete", stage="complete", percent=100,
                               message=f"Saved {len(plan['sections'])} split images",
                               sections=len(plan["sections"]), folder=str(destination))
    except Exception as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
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
        raise HTTPException(500, "Could not finish moving the chapters. Check the destination and available space.") from exc
    finally:
        chapter_operations.release()


def update_chapter_workflow(progress_id, *, stage=None, percent=None, message=None,
                            status=None, series=None, chapter=None, chapters=None, error=None):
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
    try:
        def download_operation(report, cancellation):
            def report_download(percent):
                report(percent)
                update_chapter_workflow(progress_id, percent=percent,
                                        message=f"Downloading chapters · {percent}%")

            return download_series(request.url, request.start, request.end, DOWNLOADS,
                                   report_progress=report_download, cancellation=cancellation)

        downloaded = run_download(progress_id, download_operation)
        if downloaded.get("cancelled"):
            update_chapter_workflow(progress_id, status="cancelled", message="Download cancelled")
            with chapter_workflow_lock:
                for step in chapter_workflow_jobs[progress_id]["steps"]:
                    if step["status"] == "running":
                        step["status"] = "cancelled"
            return

        series_folder = Path(downloaded["folder"]).resolve()
        if not series_folder.is_relative_to(DOWNLOADS.resolve()):
            raise ValueError("The downloaded series folder is outside Bliss downloads.")
        series_name = series_folder.name
        chapter_names = downloaded["chapter_folders"]
        if not chapter_names:
            raise ValueError("The download did not return any chapters to prepare.")
        folders = [chapter_folder(DOWNLOADS, series_name, name) for name in chapter_names]
        update_chapter_workflow(progress_id, series=series_name, chapters=chapter_names)

        begin_chapter_workflow_step(progress_id, "renumber", "Renumbering pages")
        renumber_results = []
        chapter_operations.acquire("renumbering pages")
        try:
            for index, folder in enumerate(folders):
                update_chapter_workflow(progress_id, chapter=folder.name,
                                        message=f"Renumbering {folder.name} · {index + 1} of {len(folders)}")
                renumber_results.append(renumber_chapter(folder))
                update_chapter_workflow(progress_id, percent=100 * (index + 1) / len(folders))
        finally:
            chapter_operations.release()

        begin_chapter_workflow_step(progress_id, "stitch", "Stitching chapters")
        chapter_operations.acquire("stitching chapters")
        try:
            for index, folder in enumerate(folders):
                update_chapter_workflow(progress_id, chapter=folder.name,
                                        message=f"Stitching {folder.name} · {index + 1} of {len(folders)}")
                if renumber_results[index]["renamed"] or latest_strip(folder) is None:
                    def report_stitch(fraction, index=index):
                        update_chapter_workflow(progress_id, percent=100 * (index + fraction) / len(folders))

                    stitch_chapter(folder, report_progress=report_stitch)
                update_chapter_workflow(progress_id, percent=100 * (index + 1) / len(folders))
        finally:
            chapter_operations.release()

        begin_chapter_workflow_step(progress_id, "detect", "Detecting panels")
        for index, folder in enumerate(folders):
            update_chapter_workflow(progress_id, chapter=folder.name,
                                    message=f"Detecting panels · {folder.name} · {index + 1} of {len(folders)}")
            chapter_operations.acquire_detection(series_folder, folder.name)
            try:
                with open_strip(folder, exact=True) as (strip, source):
                    prior = read_review(folder, source)
                    if prior is None:
                        def report_detection(percent, index=index):
                            update_chapter_workflow(progress_id,
                                                    percent=100 * (index + percent / 100) / len(folders))

                        boxes = detect_panels(strip, ROOT / "models", report_detection)
                        save_review(folder, source, boxes)
            finally:
                chapter_operations.release_detection()
            update_chapter_workflow(progress_id, percent=100 * (index + 1) / len(folders))

        begin_chapter_workflow_step(progress_id, "complete", "Chapter preparation complete")
        update_chapter_workflow(progress_id, status="complete", message=(
            f"Ready: {len(folders)} {('chapter' if len(folders) == 1 else 'chapters')} downloaded, stitched, and detected."
        ))
        with chapter_workflow_lock:
            job = chapter_workflow_jobs[progress_id]
            job["stage"] = "complete"
            job["steps"][-1]["status"] = "complete"
            job["steps"][-1]["percent"] = 100
    except Exception as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        message = detail or "Chapter preparation failed."
        update_chapter_workflow(progress_id, status="failed", error=message,
                                message=f"Stopped during {chapter_workflow_snapshot(progress_id)['stage']}")
        with chapter_workflow_lock:
            job = chapter_workflow_jobs.get(progress_id)
            if job:
                for step in job["steps"]:
                    if step["key"] == job["stage"]:
                        step["status"] = "failed"
                        break


install_narration(app, DOWNLOADS)
install_preview(app, DOWNLOADS, lock=chapter_operations)
install_shorts(app, DOWNLOADS, lock=chapter_operations)
app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True))
