import logging
from abc import ABC, abstractmethod
from collections.abc import Sequence
from pathlib import Path
from typing import ClassVar

from typing_extensions import override

from betabox_robotics.audio import (
    Audio,
    AudioStatus,
    MelodyNote,
    NoteValue,
)
from betabox_robotics.audio.client import AudioClient
from betabox_robotics.audio.exceptions import (
    PlaybackOwnershipError,
)
from betabox_robotics.camera import CameraMountStatus
from betabox_robotics.drive import DriveStatus
from betabox_robotics.sensors import (
    BatteryReading,
    BatteryState,
    GrayscaleReading,
    SensorsStatus,
    UltrasonicReading,
)
from betabox_robotics.system import MediaPaths, System, SystemHealth, SystemStatus
from betabox_robotics.vision import (
    ClientDetection,
    ClientDetectionStatus,
    ClientMetadata,
    ClientRecording,
    ClientSnapshot,
    ClientStreamOverlayStatus,
    ClientVisionStatistics,
    VisionClient,
)

from .capabilities import RobotCapability
from .health import HealthCheck, RobotHealth
from .robot import Robot
from .subsystems import (
    CameraMountSubsystem,
    DriveSubsystem,
    SensorsSubsystem,
)

logger = logging.getLogger(__name__)


def _validate_name(
    value: object,
    *,
    name: str,
) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")

    normalized = value.strip()

    if not normalized:
        raise ValueError(f"{name} cannot be empty")

    return normalized


def _detection_area(
    detection: ClientDetection,
) -> float:
    value = detection.data.get(
        "area",
        0.0,
    )

    if isinstance(value, bool):
        return 0.0

    if not isinstance(
        value,
        int | float | str,
    ):
        return 0.0

    try:
        area = float(value)
    except ValueError:
        return 0.0

    return max(
        area,
        0.0,
    )


class CarRobot(
    Robot,
    ABC,
):
    """
    Base class for car-style Betabox robots.

    Concrete car implementations are responsible for constructing their
    hardware-backed subsystems.

    This class also provides beginner-friendly convenience methods that
    delegate to the underlying subsystem APIs.
    """

    capabilities: ClassVar[frozenset[RobotCapability]] = frozenset(
        {
            RobotCapability.DRIVE,
            RobotCapability.SENSORS,
            RobotCapability.VISION,
            RobotCapability.AUDIO,
            RobotCapability.SYSTEM,
        }
    )

    _recording_started_by_robot: bool

    def __init__(self) -> None:
        super().__init__()
        self._recording_started_by_robot = False

    @property
    @abstractmethod
    def drive(
        self,
    ) -> DriveSubsystem:
        """Return the robot drive subsystem."""
        ...

    @property
    @abstractmethod
    def sensors(
        self,
    ) -> SensorsSubsystem:
        """Return the robot sensor subsystem."""
        ...

    @property
    @abstractmethod
    def camera_mount(
        self,
    ) -> CameraMountSubsystem:
        """Return the robot camera mount."""
        ...

    @property
    @abstractmethod
    def vision(self) -> VisionClient:
        """Return the robot Vision client."""
        ...

    @property
    @abstractmethod
    def audio(self) -> Audio | AudioClient:
        """Return the robot audio subsystem."""
        ...

    @property
    @abstractmethod
    def system(self) -> System:
        """Return the robot system subsystem."""
        ...

    def forward(self, speed: float) -> None:
        self._require_ready()
        self.drive.forward(speed)

    def backward(self, speed: float) -> None:
        self._require_ready()
        self.drive.backward(speed)

    def stop(self) -> None:
        self._require_ready()
        self.drive.stop()

    def left(self, angle: float = 30) -> None:
        self._require_ready()
        self.drive.left(angle)

    def right(self, angle: float = 30) -> None:
        self._require_ready()
        self.drive.right(angle)

    def center(self) -> None:
        self._require_ready()
        self.drive.center()

    def look(
        self,
        *,
        pan: float | None = None,
        tilt: float | None = None,
        smooth: bool = True,
    ) -> None:
        self._require_ready()

        self.camera_mount.look(
            pan=pan,
            tilt=tilt,
            smooth=smooth,
        )

    def camera_pan(
        self,
        angle: float,
        *,
        smooth: bool = True,
    ) -> None:
        self._require_ready()

        self.camera_mount.pan(
            angle,
            smooth=smooth,
        )

    def camera_tilt(
        self,
        angle: float,
        *,
        smooth: bool = True,
    ) -> None:
        self._require_ready()

        self.camera_mount.tilt(
            angle,
            smooth=smooth,
        )

    def look_center(
        self,
        *,
        smooth: bool = True,
    ) -> None:
        self._require_ready()

        self.camera_mount.center(
            smooth=smooth,
        )

    def camera_mount_status(
        self,
    ) -> CameraMountStatus:
        self._require_ready()
        return self.camera_mount.status()

    def drive_status(self) -> DriveStatus:
        self._require_ready()
        return self.drive.status()

    def say(self, text: str) -> None:
        self._require_ready()
        self.audio.say(text)

    def play(self, sound: str | Path) -> None:
        self._require_ready()
        self.audio.play(sound)

    def play_note(self, note_or_frequency: NoteValue, duration: float) -> None:
        self._require_ready()
        self.audio.play_note(note_or_frequency, duration)

    def play_melody(self, notes: Sequence[MelodyNote], *, gap: float = 0.0) -> None:
        self._require_ready()
        self.audio.play_melody(notes, gap=gap)

    def stop_audio(self) -> None:
        self._require_ready()
        self.audio.stop()

    def is_audio_playing(self) -> bool:
        self._require_ready()
        return self.audio.is_playing()

    # Ultrasonic
    def distance(self, samples: int = 10) -> float:
        self._require_ready()
        return self.sensors.ultrasonic.distance(samples)

    def distance_reading(
        self,
        samples: int = 10,
    ) -> UltrasonicReading:
        self._require_ready()

        return self.sensors.ultrasonic.reading(
            samples=samples,
        )

    # Battery
    def battery_voltage(self) -> float:
        self._require_ready()
        return self.sensors.battery.voltage()

    def is_battery_low(self) -> bool:
        self._require_ready()
        return self.sensors.battery.is_low()

    def is_battery_critical(self) -> bool:
        self._require_ready()
        return self.sensors.battery.is_critical()

    def battery_status(self) -> BatteryState:
        self._require_ready()
        return self.sensors.battery.status()

    def battery_reading(self) -> BatteryReading:
        self._require_ready()
        return self.sensors.battery.reading()

    # Line sensor
    def line_status(self, threshold: float = 0.5) -> list[int]:
        self._require_ready()
        return self.sensors.grayscale.status(threshold=threshold)

    def line_values(self) -> list[int]:
        self._require_ready()
        return self.sensors.grayscale.read()

    def line_normalized(self) -> list[float]:
        self._require_ready()
        return self.sensors.grayscale.normalized()

    def line_reading(
        self,
        *,
        threshold: float = 0.5,
    ) -> GrayscaleReading:
        self._require_ready()

        return self.sensors.grayscale.reading(
            threshold=threshold,
        )

    def is_vision_running(self) -> bool:
        self._require_ready()
        return self.vision.statistics().running

    def sensors_status(self) -> SensorsStatus:
        self._require_ready()
        return self.sensors.status()

    def snapshot(
        self,
        *,
        filename: str | None = None,
        overlay: bool = False,
        source: str | None = None,
    ) -> ClientSnapshot:
        self._require_ready()
        return self.vision.snapshot(
            filename=filename,
            overlay=overlay,
            source=source,
        )

    def capture(
        self,
        *,
        filename: str | None = None,
        overlay: bool = False,
        source: str | None = None,
    ) -> ClientSnapshot:
        return self.snapshot(
            filename=filename,
            overlay=overlay,
            source=source,
        )

    def start_recording(
        self,
        *,
        filename: str | None = None,
        overlay: bool = False,
        source: str | None = None,
    ) -> Path:
        self._require_ready()

        path = self.vision.start_recording(
            filename=filename,
            overlay=overlay,
            source=source,
        )

        self._recording_started_by_robot = True
        return path

    def stop_recording(self) -> ClientRecording:
        self._require_ready()

        recording = self.vision.stop_recording()
        self._recording_started_by_robot = False
        return recording

    def is_recording(self) -> bool:
        self._require_ready()
        return self.vision.statistics().recording.active

    def vision_stats(self) -> ClientVisionStatistics:
        self._require_ready()
        return self.vision.statistics()

    def metadata(self, source: str | None = None) -> ClientMetadata | None:
        self._require_ready()
        return self.vision.metadata(source)

    def _detections(
        self,
        source: str,
        *,
        label: str | None = None,
    ) -> list[ClientDetection]:
        source_value = _validate_name(
            source,
            name="source",
        )

        metadata = self.metadata(source_value)

        if metadata is None:
            return []

        detections = metadata.detections

        if label is None:
            return list(detections)

        normalized_label = _validate_name(
            label,
            name="label",
        ).casefold()

        return [
            detection
            for detection in detections
            if (detection.label.casefold() == normalized_label)
        ]

    def enable_detection(self, name: str) -> ClientDetectionStatus:
        self._require_ready()
        return self.vision.enable_detection(name)

    def enable_color_detection(
        self,
        colors: str | Sequence[str] | None = None,
        *,
        min_area: float | None = None,
    ) -> ClientDetectionStatus:
        self._require_ready()

        return self.vision.enable_color_detection(
            colors,
            min_area=min_area,
        )

    def disable_detection(self, name: str) -> ClientDetectionStatus:
        self._require_ready()
        return self.vision.disable_detection(name)

    def disable_color_detection(
        self,
    ) -> ClientDetectionStatus:
        return self.disable_detection("color")

    def detection_status(self) -> ClientDetectionStatus:
        self._require_ready()
        return self.vision.detection_status()

    def sees_color(
        self,
        color: str,
    ) -> bool:
        return bool(
            self._detections(
                "color",
                label=color,
            )
        )

    def color_count(
        self,
        color: str,
    ) -> int:
        return len(
            self._detections(
                "color",
                label=color,
            )
        )

    def visible_colors(self) -> list[str]:
        return sorted({detection.label for detection in self._detections("color")})

    def largest_color(
        self,
        color: str | None = None,
    ) -> ClientDetection | None:
        detections = self._detections(
            "color",
            label=color,
        )

        if not detections:
            return None

        return max(
            detections,
            key=_detection_area,
        )

    def color_center(
        self,
        color: str,
    ) -> tuple[int, int] | None:
        detection = self.largest_color(color)

        if detection is None:
            return None

        return detection.center

    def color_area(
        self,
        color: str,
    ) -> float | None:
        detection = self.largest_color(color)

        if detection is None:
            return None

        return _detection_area(detection)

    def sees_face(self) -> bool:
        return bool(self._detections("face"))

    def face_count(self) -> int:
        return len(self._detections("face"))

    def largest_face(self) -> ClientDetection | None:
        detections = self._detections("face")

        if not detections:
            return None

        def box_area(
            detection: ClientDetection,
        ) -> int:
            if detection.box is None:
                return 0

            _, _, width, height = detection.box
            return width * height

        return max(
            detections,
            key=box_area,
        )

    def face_center(
        self,
    ) -> tuple[int, int] | None:
        detection = self.largest_face()

        if detection is None:
            return None

        return detection.center

    def face_centers(
        self,
    ) -> list[tuple[int, int]]:
        return [
            detection.center
            for detection in self._detections("face")
            if detection.center is not None
        ]

    def enable_stream_overlay(
        self,
        source: str | None = None,
    ) -> ClientStreamOverlayStatus:
        self._require_ready()
        return self.vision.enable_stream_overlay(source)

    def disable_stream_overlay(
        self,
    ) -> ClientStreamOverlayStatus:
        self._require_ready()
        return self.vision.disable_stream_overlay()

    def hostname(self) -> str:
        self._require_ready()
        return self.system.hostname()

    def ip_addresses(
        self,
    ) -> tuple[str, ...]:
        self._require_ready()
        return self.system.ip_addresses()

    def media_paths(self) -> MediaPaths:
        self._require_ready()
        return self.system.media_paths()

    def ensure_media_paths(self) -> MediaPaths:
        self._require_ready()
        return self.system.ensure_media_paths()

    def status(self) -> SystemStatus:
        return self.system_status()

    def system_status(self) -> SystemStatus:
        self._require_ready()
        return self.system.status()

    def health(self) -> RobotHealth:
        self._require_ready()
        checks: list[HealthCheck] = []

        system_health = self.system.health()
        checks.append(
            HealthCheck(
                name="system",
                ok=system_health.ok,
                message="; ".join(system_health.messages),
            )
        )

        battery_critical = self.is_battery_critical()
        battery_status = self.battery_status()

        checks.append(
            HealthCheck(
                name="battery",
                ok=not battery_critical,
                message=(
                    f"battery status: {battery_status.value}"
                    if battery_critical
                    else ""
                ),
            )
        )

        return RobotHealth(
            ok=all(check.ok for check in checks),
            checks=tuple(checks),
        )

    def system_health(self) -> SystemHealth:
        self._require_ready()
        return self.system.health()

    def audio_status(self) -> AudioStatus:
        self._require_ready()
        return self.audio.status()

    @override
    def stop_all(self) -> None:
        self.require_open()

        if self._recording_started_by_robot:
            try:
                _ = self.vision.stop_recording()
            except Exception:
                logger.exception("Failed to stop robot-started recording.")
            finally:
                self._recording_started_by_robot = False

        try:
            self.drive.stop()
        except Exception:
            logger.exception("Failed to stop drive subsystem.")

        try:
            self.audio.stop()

        except PlaybackOwnershipError:
            # Another account owns the shared Audio service.
            # Do not interfere with its playback.
            pass

        except Exception:
            logger.exception("Failed to stop audio subsystem.")

        system_stop_all = getattr(
            self.system,
            "stop_all",
            None,
        )

        if callable(system_stop_all):
            try:
                _ = system_stop_all()
            except Exception:
                logger.exception("Failed to stop system subsystem.")

        super().stop_all()

    def _require_ready(self) -> None:
        self.require_started()
