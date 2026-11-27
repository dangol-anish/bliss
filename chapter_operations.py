"""Coordinate access to chapter files during downloads and processing."""
from pathlib import Path
from threading import Lock

from fastapi import HTTPException


class ChapterOperations:
    def __init__(self):
        self._lock = Lock()
        self._exclusive = None
        self._downloading = False
        self._download_series = set()
        self._detection = None
        self._chapter_writers = {}
        self._review_writers = {}
        self._chapter_readers = {}

    @staticmethod
    def _key(folder, chapter):
        return str(Path(folder).resolve()), str(chapter)

    def acquire(self, description):
        with self._lock:
            blocker = self._blocker()
            if blocker:
                raise HTTPException(409, f"Cannot start {description} while {blocker}.")
            self._exclusive = description

    def acquire_chapter(self, description, folder, chapter):
        """Take a write lock on one chapter without blocking unrelated review work."""
        key = self._key(folder, chapter)
        with self._lock:
            if self._exclusive:
                raise HTTPException(409, f"Cannot start {description} while Bliss is {self._exclusive}.")
            blocker = self._chapter_blocker(key)
            if blocker:
                raise HTTPException(409, f"Cannot start {description} while {blocker}.")
            self._chapter_writers[key] = description
        return key

    def acquire_downloaded_chapter(self, description, folder):
        """Process a completed chapter while the downloader fetches later chapters."""
        return self.acquire_chapter(description, folder.parent, folder.name)

    def release_chapter(self, key):
        with self._lock:
            self._chapter_writers.pop(key, None)

    def acquire_review(self, description, folder, chapter):
        """Write only the panel-review JSON; previews may keep reading artwork."""
        key = self._key(folder, chapter)
        with self._lock:
            if self._exclusive:
                raise HTTPException(409, f"Cannot start {description} while Bliss is {self._exclusive}.")
            if key in self._chapter_writers:
                raise HTTPException(409, f"Cannot start {description} while {self._chapter_writers[key]}.")
            if key in self._review_writers:
                raise HTTPException(409, f"Cannot start {description} while {self._review_writers[key]}.")
            self._review_writers[key] = description
        return key

    def release_review(self, key):
        with self._lock:
            self._review_writers.pop(key, None)

    def acquire_read(self, description, chapters):
        """Protect chapter artwork while it is read; unrelated downloads may continue."""
        keys = tuple(dict.fromkeys(self._key(folder, chapter) for folder, chapter in chapters))
        with self._lock:
            if self._exclusive:
                raise HTTPException(409, f"Cannot start {description} while Bliss is {self._exclusive}.")
            for key in keys:
                if key[0] in {str(Path(folder).resolve()) for folder in self._download_series}:
                    raise HTTPException(409, f"Cannot start {description} while Bliss is downloading this series.")
                blocker = self._chapter_blocker(key, allow_review_writer=True)
                if blocker:
                    raise HTTPException(409, f"Cannot start {description} while {blocker}.")
            for key in keys:
                self._chapter_readers[key] = self._chapter_readers.get(key, 0) + 1
        return keys

    def release_read(self, keys):
        with self._lock:
            for key in keys:
                count = self._chapter_readers.get(key, 0) - 1
                if count > 0:
                    self._chapter_readers[key] = count
                else:
                    self._chapter_readers.pop(key, None)

    def release(self):
        with self._lock:
            self._exclusive = None

    def acquire_download(self):
        with self._lock:
            if self._exclusive:
                raise HTTPException(409, f"Cannot start a download while Bliss is {self._exclusive}.")
            if self._downloading:
                raise HTTPException(409, "Bliss is already downloading chapters.")
            self._downloading = True

    def reserve_download_series(self, folder):
        series_key = str(Path(folder).resolve())
        with self._lock:
            if self._detection and str(Path(self._detection[0]).resolve()) == series_key:
                raise HTTPException(409, f"Cannot download {folder.name} while {self._detection_label()}.")
            for locks, label in (
                (self._chapter_writers, "chapter processing"),
                (self._review_writers, "saving panel edits"),
                (self._chapter_readers, "reading a chapter for a Short or preview"),
            ):
                if any(key[0] == series_key for key in locks):
                    raise HTTPException(409, f"Cannot download {folder.name} while Bliss is {label} for this series.")
            self._download_series.add(Path(series_key))

    def release_download(self):
        with self._lock:
            self._download_series.clear()
            self._downloading = False

    def acquire_detection(self, folder, chapter):
        key = self._key(folder, chapter)
        with self._lock:
            if self._exclusive:
                raise HTTPException(409, f"Cannot detect panels while Bliss is {self._exclusive}.")
            if self._detection:
                raise HTTPException(409, f"Cannot detect panels while {self._detection_label()}.")
            if self._downloading and folder in self._download_series:
                raise HTTPException(409, f"Cannot detect panels while Bliss is downloading {folder.name}.")
            blocker = self._chapter_blocker(key)
            if blocker:
                raise HTTPException(409, f"Cannot detect panels while {blocker}.")
            self._chapter_writers[key] = f"detecting panels for {folder.name}, {chapter}"
            self._detection = (folder, chapter, key)

    def release_detection(self):
        with self._lock:
            if self._detection:
                self._chapter_writers.pop(self._detection[2], None)
            self._detection = None

    def _detection_label(self):
        folder, chapter, _ = self._detection
        return f"Bliss is detecting panels for {folder.name}, {chapter}"

    def _chapter_blocker(self, key, *, allow_review_writer=False):
        if key in self._chapter_writers:
            return f"Bliss is {self._chapter_writers[key]}"
        if not allow_review_writer and key in self._review_writers:
            return f"Bliss is {self._review_writers[key]}"
        if self._chapter_readers.get(key):
            return "Bliss is rendering a preview of this chapter"
        return None

    def _blocker(self):
        if self._exclusive:
            return f"Bliss is {self._exclusive}"
        if self._detection:
            return self._detection_label()
        if self._downloading:
            return "Bliss is downloading chapters"
        if self._chapter_writers:
            return "Bliss is processing a chapter"
        if self._review_writers:
            return "Bliss is saving panel edits"
        if self._chapter_readers:
            return "Bliss is rendering a preview"
        return None
