from __future__ import annotations

import os
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from time import sleep
from typing import Self

from betabox_robotics.calibration import (
    CalibrationManager,
    CalibrationStorageError,
    RobotCalibration,
)
from betabox_robotics.calibration.models import (
    CameraMountCalibration,
    MotorCalibration,
    SteeringCalibration,
)
from betabox_robotics.camera import CameraMount
from betabox_robotics.config import DEFAULT_PLATFORM_CONFIG
from betabox_robotics.drive import Drive
from betabox_robotics.hardware import (
    ADC,
    I2C,
    PWM,
    HardwareError,
    Motor,
    Pin,
    PinMode,
    Servo,
    close_gpio_factory,
)
from betabox_robotics.hardware.ownership import RobotOwnership
from betabox_robotics.robots.defaults import BETABOX_CAR
from betabox_robotics.sensors import (
    Battery,
    Grayscale,
    Ultrasonic,
)

from .errors import (
    RobotRuntimeControlBusyError,
    RobotRuntimeControlError,
    RobotRuntimeError,
)
from .protocol import RuntimeStatus

CONTROL_LEASE_TIMEOUT = 2.0
MAX_ULTRASONIC_ATTEMPTS = 10


class RobotRuntime:
    """Long-lived owner of Betabox robot hardware access."""

    _ownership: RobotOwnership
    _running: bool

    _lease_lock: threading.RLock
    _control_owner: str | None
    _control_token: str | None
    _control_uid: int | None

    _control_expires_at: float | None

    _i2c: I2C | None
    _battery: Battery | None
    _grayscale: Grayscale | None
    _ultrasonic: Ultrasonic | None
    _drive: Drive | None
    _camera_mount: CameraMount | None

    _calibration_manager: CalibrationManager

    def __init__(
        self,
        calibration_manager: CalibrationManager | None = None,
    ) -> None:
        self._calibration_manager = (
            calibration_manager
            if calibration_manager is not None
            else CalibrationManager(DEFAULT_PLATFORM_CONFIG.paths.calibration_file)
        )

        self._ownership = RobotOwnership(
            owner="Betabox Robot Runtime",
        )

        self._lease_lock = threading.RLock()
        self._operation_cancelled: Callable[[], bool] | None = None
        self._control_owner = None
        self._control_token = None
        self._control_uid = None
        self._control_expires_at = None

        self._i2c = None
        self._battery = None
        self._grayscale = None
        self._ultrasonic = None
        self._drive = None
        self._camera_mount = None

        self._running = False

    def _initialize_hardware(
        self,
    ) -> None:
        i2c: I2C | None = None
        battery: Battery | None = None
        grayscale: Grayscale | None = None
        ultrasonic: Ultrasonic | None = None

        left_motor: Motor | None = None
        right_motor: Motor | None = None
        steering: Servo | None = None
        drive: Drive | None = None
        camera_mount: CameraMount | None = None

        try:
            i2c = I2C(
                address=ADC.ADDRESSES,
            )

            battery_config = BETABOX_CAR.sensors.battery

            battery = Battery(
                ADC(
                    battery_config.channel,
                    bus=i2c,
                ),
                scale=battery_config.scale,
                low_voltage=battery_config.low_voltage,
                critical_voltage=battery_config.critical_voltage,
            )

            grayscale_config = BETABOX_CAR.sensors.grayscale

            grayscale = Grayscale(
                left=ADC(
                    grayscale_config.left,
                    bus=i2c,
                ),
                middle=ADC(
                    grayscale_config.middle,
                    bus=i2c,
                ),
                right=ADC(
                    grayscale_config.right,
                    bus=i2c,
                ),
                reference=grayscale_config.reference,
            )

            ultrasonic_config = BETABOX_CAR.sensors.ultrasonic

            ultrasonic = Ultrasonic.default(
                ultrasonic_config,
            )

            drive_config = BETABOX_CAR.drive
            calibration = self._calibration_manager.load()

            left_config = drive_config.left_motor
            right_config = drive_config.right_motor
            steering_config = drive_config.steering

            left_motor = Motor(
                PWM(
                    left_config.pwm,
                    bus=i2c,
                ),
                Pin(
                    left_config.direction,
                    mode=PinMode.OUT,
                ),
                reversed=left_config.reversed,
            )

            right_motor = Motor(
                PWM(
                    right_config.pwm,
                    bus=i2c,
                ),
                Pin(
                    right_config.direction,
                    mode=PinMode.OUT,
                ),
                reversed=right_config.reversed,
            )

            steering = Servo(
                steering_config.servo,
                bus=i2c,
                min_angle=steering_config.min_angle,
                max_angle=steering_config.max_angle,
                offset=calibration.steering.offset,
            )

            drive = Drive(
                left_motor=left_motor,
                right_motor=right_motor,
                steering=steering,
                left_trim=calibration.motors.left_trim,
                right_trim=calibration.motors.right_trim,
            )

            camera_mount_config = BETABOX_CAR.camera_mount

            camera_mount = CameraMount.default(
                camera_mount_config,
                pan_offset=calibration.camera_mount.pan_offset,
                tilt_offset=calibration.camera_mount.tilt_offset,
                bus=i2c,
            )

        except (
            HardwareError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ):
            for component in (
                steering,
                right_motor,
                left_motor,
            ):
                if component is None:
                    continue

                try:
                    component.close()
                except (
                    HardwareError,
                    OSError,
                    RuntimeError,
                ):
                    pass

            if ultrasonic is not None:
                try:
                    ultrasonic.close()
                except (
                    HardwareError,
                    OSError,
                    RuntimeError,
                ):
                    pass

            if grayscale is not None:
                try:
                    grayscale.close()
                except (
                    HardwareError,
                    OSError,
                    RuntimeError,
                ):
                    pass

            if battery is not None:
                try:
                    battery.close()
                except (
                    HardwareError,
                    OSError,
                    RuntimeError,
                ):
                    pass

            if i2c is not None:
                try:
                    i2c.close()
                except (
                    HardwareError,
                    OSError,
                    RuntimeError,
                ):
                    pass

            try:
                close_gpio_factory()
            except (
                OSError,
                RuntimeError,
            ):
                pass

            raise

        self._i2c = i2c
        self._battery = battery
        self._grayscale = grayscale
        self._ultrasonic = ultrasonic
        self._drive = drive
        self._camera_mount = camera_mount

    def _close_hardware(
        self,
    ) -> None:
        camera_mount = self._camera_mount
        drive = self._drive
        ultrasonic = self._ultrasonic
        grayscale = self._grayscale
        battery = self._battery
        i2c = self._i2c

        self._camera_mount = None
        self._drive = None
        self._ultrasonic = None
        self._grayscale = None
        self._battery = None
        self._i2c = None

        first_error: HardwareError | OSError | RuntimeError | None = None

        # Stop drive output before closing any other hardware. Drive.close()
        # also attempts a stop, but its best-effort helper can suppress errors.
        if drive is not None:
            try:
                drive.emergency_stop()
            except (HardwareError, OSError, RuntimeError) as exc:
                first_error = exc
            try:
                drive.close()
            except (HardwareError, OSError, RuntimeError) as exc:
                if first_error is None:
                    first_error = exc

        if camera_mount is not None:
            try:
                camera_mount.close()
            except (HardwareError, OSError, RuntimeError) as exc:
                if first_error is None:
                    first_error = exc

        if ultrasonic is not None:
            try:
                ultrasonic.close()
            except (
                HardwareError,
                OSError,
                RuntimeError,
            ) as exc:
                if first_error is None:
                    first_error = exc

        if grayscale is not None:
            try:
                grayscale.close()
            except (
                HardwareError,
                OSError,
                RuntimeError,
            ) as exc:
                if first_error is None:
                    first_error = exc

        if battery is not None:
            try:
                battery.close()
            except (
                HardwareError,
                OSError,
                RuntimeError,
            ) as exc:
                if first_error is None:
                    first_error = exc

        if i2c is not None:
            try:
                i2c.close()
            except (
                HardwareError,
                OSError,
                RuntimeError,
            ) as exc:
                if first_error is None:
                    first_error = exc

        try:
            close_gpio_factory()
        except (
            OSError,
            RuntimeError,
        ) as exc:
            if first_error is None:
                first_error = exc

        if first_error is not None:
            raise first_error

    @staticmethod
    def _validate_control_owner(
        owner: object,
    ) -> str:
        if not isinstance(
            owner,
            str,
        ):
            raise TypeError("control owner must be a string")

        result = owner.strip()

        if not result:
            raise ValueError("control owner cannot be empty")

        return result

    @contextmanager
    def operation_guard(self, cancelled: Callable[[], bool]) -> Iterator[None]:
        """Hardware-thread-only cancellation guard for one socket request."""
        previous = self._operation_cancelled
        self._operation_cancelled = cancelled
        try:
            yield
        finally:
            self._operation_cancelled = previous

    def _require_control(self, token: str) -> Drive:
        """Hardware-thread-only validation; stop an expired lease before proceeding."""
        with self._lease_lock:
            now = time.monotonic()
            expires_at = self._control_expires_at
            expired = expires_at is not None and now >= expires_at
            if not expired:
                self._validate_live_lease_locked(token, now)
                drive = self._drive
                if drive is None:
                    raise RobotRuntimeError("drive hardware is not initialized")
        if expired:
            self._expire_control()
            raise RobotRuntimeControlError("robot control lease expired")

        cancelled = self._operation_cancelled
        if cancelled is not None and cancelled():
            self.request_control_release(token)
            self._expire_control()
            raise RobotRuntimeControlError("robot operation cancelled")

        return drive

    def authorize_control_peer(
        self,
        token: str,
        peer_uid: int,
    ) -> None:
        """Verify that a control token belongs to the authenticated UID."""

        with self._lease_lock:
            current_token = self._control_token

            if current_token is None:
                raise RobotRuntimeControlError("robot control has not been acquired")

            if not secrets.compare_digest(token, current_token):
                raise RobotRuntimeControlError("invalid robot control token")

            if self._control_uid != peer_uid:
                raise RobotRuntimeControlError(
                    "robot control belongs to another account"
                )

    def _validate_live_lease_locked(self, token: str, now: float) -> None:
        """Validate lease state with _lease_lock held; never touch hardware."""
        if not token:
            raise ValueError("control token cannot be empty")
        if not self._running:
            raise RobotRuntimeControlError("robot runtime is not running")
        current_token = self._control_token
        if current_token is None:
            raise RobotRuntimeControlError("robot control has not been acquired")
        if not secrets.compare_digest(token, current_token):
            raise RobotRuntimeControlError("invalid robot control token")
        expires_at = self._control_expires_at
        if expires_at is None or now >= expires_at:
            raise RobotRuntimeControlError("robot control lease expired")

    def _check_control_lease(
        self,
        token: str,
    ) -> None:
        """Verify that the current operation still owns control."""
        self._require_control(token)

    def _wait_with_control(
        self,
        token: str,
        duration: float,
    ) -> None:
        """Wait while continuously checking the control lease."""

        deadline = time.monotonic() + duration

        while True:
            self._check_control_lease(token)

            remaining = deadline - time.monotonic()

            if remaining <= 0:
                return

            sleep(min(0.05, remaining))

    def _clear_control(self) -> None:
        with self._lease_lock:
            self._control_owner = None
            self._control_token = None
            self._control_uid = None
            self._control_expires_at = None

    def _control_expired(self) -> bool:
        with self._lease_lock:
            expires_at = self._control_expires_at
            return expires_at is not None and time.monotonic() >= expires_at

    def _expire_control(self) -> None:
        """Hardware-thread-only: revoke, stop, then clear an expired lease."""
        with self._lease_lock:
            if self._control_token is None or not self._control_expired():
                return
            # Keep the token reserved but invalid until the stop succeeds.
            self._control_expires_at = 0.0

        drive = self._drive
        if drive is None:
            raise RobotRuntimeError("drive hardware is not initialized")
        drive.emergency_stop()
        self._clear_control()

    def poll(
        self,
    ) -> None:
        """Perform periodic runtime safety checks."""

        if not self._running:
            return

        if self._control_expired():
            self._expire_control()

    @property
    def running(
        self,
    ) -> bool:
        return self._running

    def _reload_saved_calibration(self) -> None:
        """Apply saved calibration before a new control session."""

        drive = self._drive
        camera_mount = self._camera_mount

        if drive is None or camera_mount is None:
            raise RuntimeError("robot hardware is not initialized")

        try:
            calibration = self._calibration_manager.load()
        except CalibrationStorageError as exc:
            raise RobotRuntimeControlError(
                "Cannot acquire control: saved calibration is invalid"
            ) from exc

        drive.steering.offset = calibration.steering.offset
        drive.left_trim = calibration.motors.left_trim
        drive.right_trim = calibration.motors.right_trim

        camera_mount.pan_servo.offset = calibration.camera_mount.pan_offset
        camera_mount.tilt_servo.offset = calibration.camera_mount.tilt_offset

    def acquire_control(
        self,
        owner: str,
        *,
        peer_uid: int | None = None,
    ) -> str:
        """Hardware-thread-only: acquire exclusive logical control."""
        if not self._running:
            raise RobotRuntimeError("robot runtime is not running")
        if self._drive is None:
            raise RobotRuntimeError("drive hardware is not initialized")
        owner_value = self._validate_control_owner(owner)
        self._expire_control()
        with self._lease_lock:
            if self._control_token is not None:
                current_owner = self._control_owner or "unknown"
                raise RobotRuntimeControlBusyError(
                    f"robot control is already owned by {current_owner}"
                )

        # Only the hardware thread may acquire or release control.
        self._reload_saved_calibration()
        token = secrets.token_urlsafe(32)
        with self._lease_lock:
            self._control_owner = owner_value
            self._control_token = token
            self._control_uid = peer_uid
            self._control_expires_at = time.monotonic() + CONTROL_LEASE_TIMEOUT
        return token

    def request_control_release(self, token: str) -> None:
        """Revoke a lease without hardware access; the hardware owner must poll."""
        with self._lease_lock:
            if not token:
                raise ValueError("control token cannot be empty")
            current_token = self._control_token
            if current_token is None:
                raise RobotRuntimeControlError(
                    "robot control is not currently acquired"
                )
            if not secrets.compare_digest(token, current_token):
                raise RobotRuntimeControlError("invalid robot control token")
            self._control_expires_at = 0.0

    def release_control(self, token: str) -> None:
        """Hardware-thread-only: revoke the lease before stopping the motors."""
        self.request_control_release(token)

        drive = self._drive
        if drive is None:
            raise RobotRuntimeError("drive hardware is not initialized")
        drive.emergency_stop()
        self._clear_control()

    def renew_control(self, token: str) -> None:
        """Thread-safe renewal of a still-live lease; no hardware access."""
        with self._lease_lock:
            now = time.monotonic()
            self._validate_live_lease_locked(token, now)
            self._control_expires_at = now + CONTROL_LEASE_TIMEOUT

    def start(
        self,
    ) -> None:
        """Acquire physical hardware ownership and initialize runtime hardware."""

        if self._running:
            return

        self._ownership.acquire()

        try:
            self._initialize_hardware()
        except (
            HardwareError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ):
            self._ownership.release()
            raise

        with self._lease_lock:
            self._running = True

    def stop(
        self,
    ) -> None:
        """Close runtime hardware and release robot ownership."""

        if not self._running:
            return

        with self._lease_lock:
            self._running = False
            if self._control_token is not None:
                self._control_expires_at = 0.0

        shutdown_error: HardwareError | OSError | RuntimeError | None = None

        try:
            self._close_hardware()
        except (
            HardwareError,
            OSError,
            RuntimeError,
        ) as exc:
            shutdown_error = exc
        finally:
            self._clear_control()
            self._ownership.release()

        if shutdown_error is not None:
            raise shutdown_error

    def battery_voltage(
        self,
    ) -> float:
        """Return the current battery voltage."""

        if not self._running:
            raise RuntimeError("robot runtime is not running")

        battery = self._battery

        if battery is None:
            raise RuntimeError("battery hardware is not initialized")

        return battery.voltage()

    def grayscale_values(
        self,
    ) -> tuple[int, int, int]:
        """Return the current grayscale sensor values."""

        if not self._running:
            raise RuntimeError("robot runtime is not running")

        grayscale = self._grayscale

        if grayscale is None:
            raise RuntimeError("grayscale hardware is not initialized")

        values = grayscale.read()

        if len(values) != 3:
            raise RuntimeError(
                "grayscale sensor returned an unexpected number of values"
            )

        return (
            values[0],
            values[1],
            values[2],
        )

    def ultrasonic_distance(
        self,
        *,
        samples: int = 10,
    ) -> float:
        """Return the current ultrasonic distance in centimeters."""

        if not self._running:
            raise RuntimeError("robot runtime is not running")

        if isinstance(samples, bool) or not isinstance(samples, int):
            raise TypeError("samples must be an integer")

        if not 1 <= samples <= MAX_ULTRASONIC_ATTEMPTS:
            raise ValueError(f"samples must be between 1 and {MAX_ULTRASONIC_ATTEMPTS}")

        ultrasonic = self._ultrasonic

        if ultrasonic is None:
            raise RuntimeError("ultrasonic hardware is not initialized")

        return ultrasonic.distance(
            samples=samples,
        )

    def status(
        self,
    ) -> RuntimeStatus:
        """Return the current runtime state."""

        with self._lease_lock:
            owner = self._control_owner

        return RuntimeStatus(
            ready=self._running,
            ownership_acquired=self._ownership.acquired,
            hardware_initialized=(
                self._i2c is not None
                and self._battery is not None
                and self._grayscale is not None
                and self._ultrasonic is not None
                and self._drive is not None
                and self._camera_mount is not None
            ),
            control_owner=owner,
            pid=os.getpid(),
        )

    def drive_status(
        self,
    ) -> dict[str, bool | float]:
        """Return the current drive subsystem status."""

        if not self._running:
            raise RuntimeError("robot runtime is not running")

        drive = self._drive

        if drive is None:
            raise RuntimeError("drive hardware is not initialized")

        return drive.status().to_dict()

    def camera_mount_status(
        self,
    ) -> dict[str, float | None]:
        """Return the current camera mount status."""

        if not self._running:
            raise RuntimeError("robot runtime is not running")

        camera_mount = self._camera_mount

        if camera_mount is None:
            raise RuntimeError("camera mount hardware is not initialized")

        return camera_mount.status().to_dict()

    def drive_stop(
        self,
        token: str,
    ) -> None:
        """Stop the drive subsystem for the current control owner."""

        drive = self._require_control(token)

        drive.stop(
            checkpoint=lambda: self._check_control_lease(token),
        )

    def steering_center(
        self,
        token: str,
    ) -> None:
        """Center the steering for the current control owner."""

        drive = self._require_control(token)

        drive.center(
            checkpoint=lambda: self._check_control_lease(token),
        )

    def steering_left(
        self,
        token: str,
        *,
        angle: float = 30,
    ) -> None:
        """Turn steering left for the current control owner."""

        drive = self._require_control(token)

        drive.left(
            angle,
            checkpoint=lambda: self._check_control_lease(token),
        )

    def steering_right(
        self,
        token: str,
        *,
        angle: float = 30,
    ) -> None:
        """Turn steering right for the current control owner."""

        drive = self._require_control(token)

        drive.right(
            angle,
            checkpoint=lambda: self._check_control_lease(token),
        )

    def steering_angle(
        self,
        token: str,
        angle: float,
    ) -> None:
        """Set the logical steering angle for the current control owner."""

        drive = self._require_control(token)

        drive.steering.move_to(
            angle,
            checkpoint=lambda: self._check_control_lease(token),
        )

    def drive_forward(
        self,
        token: str,
        *,
        speed: float = 20,
    ) -> None:
        """Drive forward for the current control owner."""

        drive = self._require_control(token)

        drive.forward(
            speed,
            checkpoint=lambda: self._check_control_lease(token),
        )

    def drive_backward(
        self,
        token: str,
        *,
        speed: float = 20,
    ) -> None:
        """Drive backward for the current control owner."""

        drive = self._require_control(token)

        drive.backward(
            speed,
            checkpoint=lambda: self._check_control_lease(token),
        )

    def camera_pan(
        self,
        token: str,
        angle: float,
        *,
        smooth: bool = True,
    ) -> None:
        """Pan the camera mount for the current control owner."""

        _ = self._require_control(token)

        camera_mount = self._camera_mount

        if camera_mount is None:
            raise RuntimeError("camera mount hardware is not initialized")

        camera_mount.pan(
            angle,
            smooth=smooth,
            checkpoint=lambda: self._check_control_lease(token),
        )

    def camera_tilt(
        self,
        token: str,
        angle: float,
        *,
        smooth: bool = True,
    ) -> None:
        """Tilt the camera mount for the current control owner."""

        _ = self._require_control(token)

        camera_mount = self._camera_mount

        if camera_mount is None:
            raise RuntimeError("camera mount hardware is not initialized")

        camera_mount.tilt(
            angle,
            smooth=smooth,
            checkpoint=lambda: self._check_control_lease(token),
        )

    def camera_center(
        self,
        token: str,
        *,
        smooth: bool = True,
    ) -> None:
        """Center the camera mount for the current control owner."""

        _ = self._require_control(token)

        camera_mount = self._camera_mount

        if camera_mount is None:
            raise RuntimeError("camera mount hardware is not initialized")

        camera_mount.center(
            smooth=smooth,
            checkpoint=lambda: self._check_control_lease(token),
        )

    def preview_steering_calibration(
        self,
        token: str,
        offset: float,
    ) -> None:
        drive = self._require_control(token)

        calibration = SteeringCalibration(
            offset=offset,
        )

        original_offset = drive.steering.offset

        try:
            drive.steering.offset = calibration.offset

            drive.center(
                checkpoint=lambda: self._check_control_lease(token),
            )

        finally:
            drive.steering.offset = original_offset

    def preview_camera_calibration(
        self,
        token: str,
        *,
        pan_offset: float,
        tilt_offset: float,
    ) -> None:
        self._require_control(token)

        calibration = CameraMountCalibration(
            pan_offset=pan_offset,
            tilt_offset=tilt_offset,
        )

        camera_mount = self._camera_mount

        if camera_mount is None:
            raise RuntimeError("camera mount hardware is not initialized")

        original_pan_offset = camera_mount.pan_offset
        original_tilt_offset = camera_mount.tilt_offset

        try:
            camera_mount.pan_servo.offset = calibration.pan_offset
            camera_mount.tilt_servo.offset = calibration.tilt_offset

            camera_mount.center(
                checkpoint=lambda: self._check_control_lease(token),
            )

        finally:
            camera_mount.pan_servo.offset = original_pan_offset
            camera_mount.tilt_servo.offset = original_tilt_offset

    def preview_motor_calibration(
        self,
        token: str,
        *,
        left_trim: float,
        right_trim: float,
        steering_offset: float,
    ) -> None:
        drive = self._require_control(token)

        motor_calibration = MotorCalibration(
            left_trim=left_trim,
            right_trim=right_trim,
        )

        steering_calibration = SteeringCalibration(
            offset=steering_offset,
        )

        original_left_trim = drive.left_trim
        original_right_trim = drive.right_trim
        original_steering_offset = drive.steering.offset

        checkpoint = lambda: self._check_control_lease(token)

        try:
            drive.left_trim = motor_calibration.left_trim
            drive.right_trim = motor_calibration.right_trim

            drive.steering.offset = steering_calibration.offset

            drive.center(
                checkpoint=checkpoint,
            )

            drive.forward(
                25,
                checkpoint=checkpoint,
            )

            self._wait_with_control(
                token,
                duration=1.5,
            )

            drive.stop(
                checkpoint=checkpoint,
            )

        except BaseException:
            drive.emergency_stop()
            raise

        finally:
            drive.left_trim = original_left_trim
            drive.right_trim = original_right_trim
            drive.steering.offset = original_steering_offset

    def saved_calibration(self) -> RobotCalibration:
        """Return the authoritative saved robot calibration."""
        if not self._running:
            raise RobotRuntimeError("Robot Runtime is not running")

        try:
            return self._calibration_manager.load()
        except CalibrationStorageError as exc:
            raise RobotRuntimeError("Unable to load saved robot calibration") from exc

    def close(
        self,
    ) -> None:
        self.stop()

    def __enter__(
        self,
    ) -> Self:
        self.start()

        return self

    def __exit__(
        self,
        exc_type: object,
        exc_value: object,
        traceback: object,
    ) -> None:
        self.close()
