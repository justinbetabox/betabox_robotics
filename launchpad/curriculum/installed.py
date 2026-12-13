"""Disk-backed navigation for an immutable installed curriculum release."""
from __future__ import annotations

import hashlib
from pathlib import Path

from ...curriculum_format.archive import parse_json, require
from ...curriculum_format.registry import InstalledRelease
from ...curriculum_format.semantic_validation import (
    iter_lessons, lesson_path, validate_lesson_semantics,
)
from .models import CurriculumNavigation


class InstalledCurriculum(CurriculumNavigation):
    """Read only the requested lesson; serve assets from validated paths."""

    def __init__(self, release: InstalledRelease):
        super().__init__(release.manifest)
        self.release = release
        self._records = {item["path"]: item for item in self._manifest["files"]}
        self._lessons = {
            lesson_path(course["id"], unit["id"], lesson["id"]): lesson["id"]
            for course, unit, lesson in iter_lessons(self._manifest["curriculum"])
        }

    @property
    def lesson_count(self):
        return len(self._lessons)

    def _document_for_path(self, relative):
        record = self._records[relative]
        path = self.release.payload_path(relative)
        with path.open("rb") as stream:
            data = stream.read(record["size_bytes"] + 1)
        require(len(data) == record["size_bytes"], f"Installed lesson size mismatch: {relative}")
        require(hashlib.sha256(data).hexdigest() == record["sha256"],
                f"Installed lesson checksum mismatch: {relative}")
        document = parse_json(data)
        validate_lesson_semantics(document, assets=self._assets,
                                  expected_id=self._lessons[relative])
        return document

    def get_asset_file(self, asset_id: str) -> tuple[dict, Path] | None:
        asset = self.get_asset(asset_id)
        if asset is None:
            return None
        path = self.release.payload_path(asset["path"])
        require(path.stat().st_size == self._records[asset["path"]]["size_bytes"],
                f"Installed asset size mismatch: {asset_id}")
        return asset, path
