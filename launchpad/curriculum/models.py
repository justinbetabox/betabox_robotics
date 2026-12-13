"""Navigation models for loaded curriculum content."""

from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy

from ...curriculum_format.semantic_validation import lesson_path


@dataclass(frozen=True)
class LessonSelection:
    course: dict
    unit: dict
    lesson: dict
    document: dict

    course_number: int
    unit_number: int
    lesson_number: int

    previous_lesson: dict | None
    next_lesson: dict | None


class CurriculumNavigation:
    """Shared navigation over validated curriculum metadata."""

    def __init__(self, manifest):
        self._manifest = deepcopy(manifest)

        self._assets = {
            asset["id"]: asset
            for asset in self._manifest["assets"]
        }

    @property
    def id(self):
        return self._manifest["curriculum"]["id"]

    @property
    def title(self):
        return self._manifest["curriculum"]["title"]

    @property
    def description(self):
        return self._manifest["curriculum"]["description"]

    @property
    def version(self):
        return self._manifest["curriculum_version"]

    @property
    def courses(self):
        return deepcopy(
            self._manifest["curriculum"]["courses"]
        )

    @property
    def asset_count(self):
        return len(self._assets)

    def get_asset(self, asset_id):
        return deepcopy(
            self._assets.get(asset_id)
        )

    def _document_for_path(self, path):
        raise NotImplementedError

    def get_course(self, course_slug):
        for course in self.courses:
            if course["slug"] == course_slug:
                return course

        return None

    def get_unit(self, course_slug, unit_slug):
        course = self.get_course(course_slug)

        if course is None:
            return None

        for unit in course["units"]:
            if unit["slug"] == unit_slug:
                return unit

        return None

    def get_lesson(
        self,
        course_slug,
        unit_slug,
        lesson_slug,
    ):
        """Resolve a lesson and its navigation context."""

        for course_number, course in enumerate(
            self.courses, 1
        ):
            if course["slug"] != course_slug:
                continue

            for unit_number, unit in enumerate(
                course["units"], 1
            ):
                if unit["slug"] != unit_slug:
                    continue

                lessons = unit["lessons"]

                for index, lesson in enumerate(lessons):
                    if lesson["slug"] != lesson_slug:
                        continue

                    path = lesson_path(
                        course["id"],
                        unit["id"],
                        lesson["id"],
                    )

                    previous = (
                        lessons[index - 1]
                        if index > 0
                        else None
                    )

                    following = (
                        lessons[index + 1]
                        if index + 1 < len(lessons)
                        else None
                    )

                    return LessonSelection(
                        course=course,
                        unit=unit,
                        lesson=lesson,
                        document=self._document_for_path(path),
                        course_number=course_number,
                        unit_number=unit_number,
                        lesson_number=index + 1,
                        previous_lesson=previous,
                        next_lesson=following,
                    )

        return None


class Curriculum(CurriculumNavigation):
    """Small, trusted reference fixture with in-memory payloads."""

    def __init__(self, manifest, documents, asset_payload):
        super().__init__(manifest)
        self._documents = deepcopy(documents)
        self._asset_payload = dict(asset_payload)

    @property
    def lesson_count(self):
        return len(self._documents)

    def _document_for_path(self, path):
        return deepcopy(self._documents[path])

    def get_asset_content(self, asset_id):
        asset = self.get_asset(asset_id)
        if asset is None:
            return None
        return asset, self._asset_payload[asset["path"]]
