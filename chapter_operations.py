"""Coordinate work by chapter so unrelated workflows can run concurrently."""
import os
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import HTTPException


class ChapterOperations:
    def __init__(self):
        self._lock = Lock()
        self._downloading = False
        self._leases = {}
        self._by_chapter = {}
        self._detection = None

    @staticmethod
    def _key(folder):
        return os.path.normcase(str(Path(folder).resolve()))

    def _acquire_locked(self, description, chapters):
        keys = tuple(sorted({self._key(chapter) for chapter in chapters}))
        for key in keys:
            owner = self._by_chapter.get(key)
            if owner:
                label = Path(key).name
                raise HTTPException(409, f"Cannot start {description}; {owner[1]} is using {label}.")
        token = uuid4().hex
        self._leases[token] = (description, keys)
        for key in keys:
            self._by_chapter[key] = (token, description)
        return token

    def acquire(self, description, chapters=()):
        with self._lock:
            return self._acquire_locked(description, chapters)

    def release(self, token):
        with self._lock:
            lease = self._leases.pop(token, None)
            if lease:
                for key in lease[1]:
                    if self._by_chapter.get(key, (None,))[0] == token:
                        self._by_chapter.pop(key, None)

    @contextmanager
    def reserve_chapter(self, folder, description="downloading a chapter"):
        token = self.acquire(description, [folder])
        try:
            yield
        finally:
            self.release(token)

    def acquire_download(self):
        with self._lock:
            if self._downloading:
                raise HTTPException(409, "Bliss is already downloading a batch.")
            self._downloading = True

    def release_download(self):
        with self._lock:
            self._downloading = False

    def acquire_detection(self, folder, chapter):
        with self._lock:
            if self._detection:
                raise HTTPException(409, f"Cannot detect panels while {self._detection[1]} is detecting panels.")
            token = self._acquire_locked(f"detecting panels for {chapter}", [folder])
            self._detection = (token, chapter)
            return token

    def release_detection(self, token):
        with self._lock:
            if self._detection and self._detection[0] == token:
                self._detection = None
            lease = self._leases.pop(token, None)
            if lease:
                for key in lease[1]:
                    if self._by_chapter.get(key, (None,))[0] == token:
                        self._by_chapter.pop(key, None)
