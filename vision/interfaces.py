from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, Protocol

from betabox_robotics.vision.detectors.color import HSVRangeInput
from betabox_robotics.vision.frame import Frame
from betabox_robotics.vision.metadata import Metadata
from betabox_robotics.vision.webrtc import WebRTCStreamer

ImageFormat = Literal[
    "jpg",
    "jpeg",
    "png",
]


class SnapshotDataInterface(Protocol):
    @property
    def data(
        self,
    ) -> bytes: ...

    @property
    def timestamp(
        self,
    ) -> float: ...

    @property
    def format(
        self,
    ) -> Literal[
        "jpg",
        "png",
    ]: ...


class RecordingDataInterface(Protocol):
    @property
    def data(
        self,
    ) -> bytes: ...

    @property
    def start_timestamp(
        self,
    ) -> float: ...

    @property
    def end_timestamp(
        self,
    ) -> float: ...

    @property
    def frame_count(
        self,
    ) -> int: ...

    @property
    def fps(
        self,
    ) -> float: ...

    @property
    def format(
        self,
    ) -> str: ...


class FrameProvider(Protocol):
    """
    Structural interface for objects that expose the latest available frame.

    Implementations do not necessarily own the camera. They may provide a
    frame cached by any part of the Vision pipeline.
    """

    def latest_frame(self) -> Frame:
        """Return the latest available frame."""
        ...


class VisionServiceInterface(Protocol):
    """Interface required by the WebRTC signaling server."""

    streamer: WebRTCStreamer

    def statistics(
        self,
    ) -> object: ...

    def capture_snapshot_data(
        self,
        *,
        overlay: bool = False,
        source: str | None = None,
        image_format: ImageFormat | None = None,
    ) -> SnapshotDataInterface: ...

    def start_recording(
        self,
        *,
        filename: str | None = None,
        overlay: bool = False,
        source: str | None = None,
    ) -> Path: ...

    def stop_recording_data(
        self,
    ) -> RecordingDataInterface: ...

    def discard_recording(self) -> None: ...

    def recording_active(self) -> bool: ...

    def latest_metadata(
        self,
        source: str | None = None,
    ) -> Metadata | None: ...

    def detection_names(
        self,
    ) -> list[str]: ...

    def detection_status(
        self,
    ) -> dict[str, bool]: ...

    def enable_detection(
        self,
        name: str,
    ) -> None: ...

    def disable_detection(
        self,
        name: str,
    ) -> None: ...

    def enable_color_detection(
        self,
        colors: str | Sequence[str] | None = None,
        *,
        custom_ranges: Mapping[
            str,
            HSVRangeInput,
        ]
        | None = None,
        min_area: float | None = None,
    ) -> None: ...

    def enable_stream_overlay(
        self,
        source: str | None = None,
    ) -> None: ...

    def disable_stream_overlay(
        self,
    ) -> None: ...

    def stream_overlay_status(
        self,
    ) -> dict[str, bool | str | None]: ...
